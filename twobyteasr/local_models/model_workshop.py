"""Warm, model-aware workshop used by the PySide6 desktop shell.

The workshop intentionally owns presentation and orchestration only. Runtime
backend validation remains in ``twobyteasr.app.ui.persist_asr_configuration`` and
downloads remain in ``scripts/download_models.ps1``.
"""

from __future__ import annotations
from ..providers.recording_catalog import SERVICES as RECORDING_SERVICES

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from dataclasses import dataclass, replace
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import QEvent, QObject, QPoint, QProcess, QProcessEnvironment, QRect, QRectF, QSettings, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal
from .model_loading_surface import ModelListReveal as _CardViewport
from .model_icons import model_icon, model_tile_pixmap

from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPalette, QTextCursor
from PySide6.QtWidgets import QFrame  # for dim backdrop on technical dialog
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QLayout,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from twobyteasr.download_sources import (
    classify_error_text,
    user_facing_error,
    user_facing_source_choices,
    DownloadSourceError,
)

from twobyteasr.i18n import apply_ui_language, current_language, translate, ui_literal
from twobyteasr.providers.llm_config import resolve_api_key
from twobyteasr.local_models.model_storage import ModelStorageDialog
from twobyteasr.system.processes import popen_hidden_subprocess, run_hidden_subprocess
from twobyteasr.design.ui_navigation import (NAVIGATION_QSS, WorkspaceNavigation, style_workspace_page_title,
                                      style_workspace_sidebar_heading)
from twobyteasr.design.ui_theme import WORKSHOP_TOKENS
from twobyteasr.design.themed_icons import install_themed_icon
from twobyteasr.design.ui_widgets import CategoryChip, PillLabel, StatusBadge
from twobyteasr.local_models.model_task_metadata import (
    ModelCopy, MODEL_COPY, COMPARISON_NOTE, SPEED_NOTE, SIZE_NOTE, task_for,
)

from ..i18n import bind_text

from ..i18n import tr
from ..design.typography import emphasis_qss, emphasized, weighted_font


GUI_PROFILE_ENABLED = os.environ.get("TWOBYTEASR_GUI_PROFILE") == "1"


def _play_download_result_sound(ok: bool) -> None:
    """Play one semantic system sound for a final model-download result."""
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_OK if ok else winsound.MB_ICONHAND)
    except Exception:
        from PySide6.QtWidgets import QApplication

        QApplication.beep()


class _HiddenProcessBridge(QObject):
    """QProcess facade; one worker owns tree cleanup and output completion."""

    readyReadStandardOutput = Signal()
    finished = Signal(int, object)
    _completionReady = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cwd = ""
        self._environment = QProcessEnvironment.systemEnvironment()
        self._process = None
        self._state = QProcess.ProcessState.NotRunning
        self._output = bytearray()
        self._output_lock = threading.Lock()
        self._started = threading.Event()
        self._started_ok = False
        self._generation = 0
        self._run = None
        self._completionReady.connect(self._publish_completion, Qt.ConnectionType.QueuedConnection)
        # Hiding the download dialog does not destroy it or cancel its work.
        import weakref
        reference = weakref.ref(self)
        def owner_destroyed(*_):
            owner = reference()
            if owner is not None:
                owner._request_stop("kill")
        self.destroyed.connect(owner_destroyed)

    def setProcessChannelMode(self, _mode) -> None:
        return

    def setWorkingDirectory(self, path: str) -> None:
        self._cwd = str(path or "")

    def setProcessEnvironment(self, environment: QProcessEnvironment) -> None:
        self._environment = environment

    def processEnvironment(self) -> QProcessEnvironment:
        return self._environment

    def state(self):
        return self._state

    def processId(self) -> int:
        process = self._process
        # Callers must use this bridge's cancellation when only descendants
        # remain, rather than taskkill an already exited root PID.
        return int(process.pid) if process is not None and process.poll() is None else 0

    def _append_output(self, value):
        with self._output_lock:
            self._output.extend(value)
        try:
            self.readyReadStandardOutput.emit()
        except RuntimeError:
            pass  # Qt owner was destroyed; native cleanup must still finish.

    def _diagnostic(self, message):
        from .download_diagnostics import redact
        self._append_output(("\n[部署进程] " + str(redact(message)) + "\n").encode("utf8"))

    def start(self, program: str, arguments) -> None:
        if self._state != QProcess.ProcessState.NotRunning:
            return
        self._generation += 1
        self._state = QProcess.ProcessState.Starting
        self._started.clear()
        self._started_ok = False
        self._process = None
        with self._output_lock:
            self._output.clear()
        environment = {key: self._environment.value(key) for key in self._environment.keys()}
        run = dict(generation=self._generation, process=None, launch=threading.Event(),
                   stop=threading.Event(), retry=threading.Event(),
                   reader_done=threading.Event(), done=threading.Event(),
                   errors=[], cancelled=False, stop_kind="terminate",
                   exit_code=None, published=False)
        self._run = run
        try:
            # Reserve both workers before creating a child. A failure to start
            # a Python thread must never leave an unobserved native process.
            threading.Thread(target=self._drain_output, args=(run,),
                             name="model-download-output", daemon=True).start()
            threading.Thread(target=self._own_process, args=(run,),
                             name="model-download-owner", daemon=True).start()
            process = popen_hidden_subprocess(
                [str(program), *(str(value) for value in arguments)],
                purpose="model workshop download", cwd=self._cwd or None, env=environment,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=0, own_process_tree=True,
                **({'start_new_session': True} if sys.platform == 'darwin' else {}),
            )
        except Exception as exc:
            self._run = None
            self._state = QProcess.ProcessState.NotRunning
            run["done"].set()
            run["launch"].set()
            self._diagnostic(f"无法启动：{type(exc).__name__}: {exc}")
            self._started.set()
            return  # waitForStarted's caller owns FailedToStart, not finished.
        self._process = run["process"] = process
        self._state = QProcess.ProcessState.Running
        self._started_ok = True
        self._started.set()
        run["launch"].set()

    def waitForStarted(self, timeout_ms: int) -> bool:
        return self._started.wait(max(0, timeout_ms) / 1000.0) and self._started_ok

    def readAllStandardOutput(self):
        with self._output_lock:
            value = bytes(self._output)
            self._output.clear()
        return value

    def _request_stop(self, kind):
        run = self._run
        if run is not None and not run["done"].is_set():
            run["cancelled"] = True
            run["stop_kind"] = kind
            run["stop"].set()
            run["retry"].set()

    def terminate(self) -> None:
        self._request_stop("terminate")

    def kill(self) -> None:
        self._request_stop("kill")

    def waitForFinished(self, timeout_ms: int) -> bool:
        run = self._run
        if run is None:
            return True
        if not run["done"].wait(max(0, timeout_ms) / 1000.0):
            return False
        from PySide6.QtCore import QThread
        from ..design.widget_teardown import thread_of
        if QThread.currentThread() == thread_of(self):
            self._publish_completion(run["generation"])
        return True

    def _drain_output(self, run) -> None:
        run["launch"].wait()
        if run["process"] is None:
            run["reader_done"].set()
            return
        stream = run["process"].stdout
        try:
            while True:
                chunk = stream.read(4096) if stream is not None else b""
                if not chunk:
                    break
                self._append_output(chunk)
        except Exception as exc:
            run["errors"].append(exc)
            self._diagnostic(f"输出读取失败：{type(exc).__name__}: {exc}")
            run["stop"].set()
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception as exc:
                    run["errors"].append(exc)
            run["reader_done"].set()

    def _own_process(self, run) -> None:
        run["launch"].wait()
        process = run["process"]
        if process is None:
            return
        job = getattr(process, "_request_job", None)
        try:
            while not run["stop"].is_set():
                try:
                    process.wait(timeout=.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
        except Exception as exc:
            run["errors"].append(exc)
            self._diagnostic(f"等待子程序失败：{type(exc).__name__}: {exc}")
        # No other method calls job.close(). It is not a thread-safe API.
        # A failed cleanup remains owned and Running, and may be retried only
        # after another explicit terminate/kill request.
        while True:
            run["retry"].clear()
            try:
                if job is not None:
                    job.close(timeout=3)
                elif sys.platform == "darwin":
                    import signal
                    try:
                        sig = signal.SIGKILL if run["stop_kind"] == "kill" else signal.SIGTERM
                        os.killpg(process.pid, sig)
                    except ProcessLookupError:
                        pass
                elif process.poll() is None:
                    process.kill()
                process.wait(timeout=3)
                if not run["reader_done"].wait(3):
                    raise RuntimeError("输出管道仍未关闭")
                break
            except Exception as exc:
                run["errors"].append(exc)
                self._diagnostic(f"清理未完成：{type(exc).__name__}: {exc}；保留运行状态，请再次取消。")
                run["retry"].wait()
        code = int(process.returncode)
        if run["cancelled"] or run["errors"]:
            code = code or -1
        run["exit_code"] = code
        run["done"].set()
        try:
            self._completionReady.emit(run["generation"])
        except RuntimeError:
            pass

    def _publish_completion(self, generation):
        run = self._run
        if (run is None or run["generation"] != generation
                or not run["done"].is_set() or run["published"]):
            return
        run["published"] = True
        self._state = QProcess.ProcessState.NotRunning
        code = run["exit_code"]
        status = (QProcess.ExitStatus.CrashExit if code < 0 or code >= 0x80000000
                  else QProcess.ExitStatus.NormalExit)
        self.finished.emit(code, status)

# Prefer external traceable metadata; fall back to embedded profiles for resilience.
try:
    from twobyteasr.local_models.model_evaluation_metadata import get_profile as _get_eval_profile  # type: ignore
except Exception:
    _get_eval_profile = None  # type: ignore

# Verified same-protocol benchmark groups → relative scores (1-100).
# Pure data + pure functions; snapshot ships with the app (offline-safe).
from twobyteasr.local_models.model_benchmarks import (
    API_MODEL_ALIASES as _BENCHMARK_API_ALIASES,
    DEFAULT_SCENE as _DEFAULT_BENCHMARK_SCENE,
    SCENES as _BENCHMARK_SCENES,
    assert_primary_groups_unique as _assert_primary_groups_unique,
    best_score as _benchmark_best_score,
    groups_for_model as _benchmark_groups_for_model,
    reference_api_model as _benchmark_reference_api_model,
    reference_entry as _benchmark_reference_entry,
    reference_gap as _benchmark_reference_gap,
    scene_label as _benchmark_scene_label,
    secondary_record as _benchmark_secondary_record,
    source_type_label as _benchmark_source_type_label,
)

try:
    _assert_primary_groups_unique()
except Exception:  # pragma: no cover - data invariant guard
    raise


def _auto_stage_enabled(model, runtime_settings) -> bool:
    return True


def _spoken_timeline_state(runtime_settings, model, role: str, state: str) -> str:
    """Japanese/English timing runs Qwen3-ForcedAligner whatever is chosen (2026-10-18).

    A Chinese timing model is then ``language_unused`` (installed, not
    selectable) and, when one of those is the saved choice, the Qwen3 aligner
    card is the selected one, as on the home card.
    """
    if role != "timeline" or state not in {"selected", "installed"} or model.api_preset:
        return state
    backend = _adapter_backend(model, "timeline")
    if not backend:
        return state
    from ..recognition.recognition_choices import (ALIGNED_LANGUAGES, COHERE_LANGUAGES, COHERE_TIMELINES,
                                                   LANGUAGE_ALIGNERS, MFA_LANGUAGES, MFA_TIMELINE, spoken_language)
    settings = runtime_settings if isinstance(runtime_settings, dict) else {}
    spoken = spoken_language(settings)
    if spoken == "zh" and backend in COHERE_TIMELINES:
        return "language_unused"  # Japanese only: a Chinese task is aligned by Qwen3
    if spoken not in ALIGNED_LANGUAGES:
        return state
    # MFA (experimental, 2026-10-19) aligns Japanese itself; English and Korean go to Qwen3.
    if backend == MFA_TIMELINE:
        return state if spoken in MFA_LANGUAGES else "language_unused"
    # Cohere Transcribe 2 (2026-12-08) aligns Japanese itself; other languages go to Qwen3.
    if backend in COHERE_TIMELINES:
        return state if spoken in COHERE_LANGUAGES else "language_unused"
    if backend not in LANGUAGE_ALIGNERS:
        return "language_unused"
    timeline = str(settings.get("models", {}).get("firered_asr_backend", "local"))
    mfa_keeps = ((timeline == MFA_TIMELINE and spoken in MFA_LANGUAGES)
                 or (timeline in COHERE_TIMELINES and spoken in COHERE_LANGUAGES))
    if backend == "qwen_aligner" and timeline not in LANGUAGE_ALIGNERS | {"off"} and not mfa_keeps:
        return "installed"
    return state


def _set_auto_stage_enabled(model, value: bool, runtime_settings) -> None:
    return None


@dataclass(frozen=True)
class WorkshopModel:
    key: str
    role: str
    name: str
    monogram: str
    summary: str
    mode: str
    size: str
    proof: str
    description: str
    capabilities: tuple[tuple[str, int], ...]
    extra_roles: tuple[str, ...] = ()
    install_keys: tuple[str, ...] = ()
    download_key: str | None = None
    available: bool = True
    runtime_available: bool = True
    runtime_roles: tuple[str, ...] = ()
    api_preset: str | None = None
    # 2026-12-04: further presets that run the same model (MAI-Transcribe on
    # Azure Speech and the Vercel AI Gateway besides OpenRouter). Any of them
    # in use counts as this card in use.
    api_channels: tuple[str, ...] = ()
    logo_asset: str | None = None
    icon_name: str = "fa5s.wave-square"
    icon_color: str = "#577d4d"
    icon_background: str = "#e4ebdd"
    variants: tuple[str, ...] = ()
    # P1-10: explicit supported languages for badges (concise, user-facing)
    languages: tuple[str, ...] = ()  # e.g. ("中文",) or ("多语言", "中文", "English")
    # P1-11: soft "recommended for role" marker (subtle green border + small tag)
    recommended: bool = False
    # Model capability describes what trustworthy evidence the checkpoint can
    # produce. Adapter bindings separately describe what this build has
    # actually verified and wired into each pipeline role.
    asr_capabilities: tuple[str, ...] = ()
    adapter_bindings: tuple[tuple[str, str], ...] = ()
    # Optional override for future pure diarization / review / translation models.
    # Existing models derive their task from actual checkpoint capabilities.
    model_type: str = ""
    # Models a pipeline step uses automatically once installed (no role to
    # select): the installed state shows this text instead of "接入中".
    auto_stage: str = ""
    # Host platforms the model can run on ("darwin-arm64"); empty = the
    # existing per-platform rules apply.
    platforms: tuple[str, ...] = ()


MODELS = (
    WorkshopModel(
        'haas_ja', 'primary', 'Haas-ja-v1.0', 'HA',
        '日语专用本机语音识别', 'Windows · CPU / NVIDIA CUDA', '368 MiB–1.15 GiB',
        '固定 GGUF 权重与 CrispASR 0.8.55',
        '适合日语影片、游戏直播及文字复核。使用时请指定日语。说话人请另选分离模型，精确打轴可配 Qwen3 对齐。', (),
        logo_asset='third-intelligence.png', icon_name='fa5s.language',
        extra_roles=('review', 'timeline'), install_keys=('haas_ja_q8_0',), download_key='haas_ja_q8_0',
        runtime_roles=('primary', 'review', 'timeline'), languages=('日语',), platforms=('win32-x86_64',),
        asr_capabilities=('ASR_TEXT', 'TIMESTAMP'),
        adapter_bindings=(('primary', 'haas_ja'), ('review', 'haas_ja'), ('timeline', 'haas_native')),
    ),
    # 2026-12-08: Cohere Transcribe 2 (Apache-2.0, released 2026-12-07), offered for
    # Japanese only: primary, review, and a timeline aligner with the model's own
    # alignment heads (recognition/cohere_backend.py; Python 3.12 + Transformers 5.27 runtime).
    WorkshopModel(
        'cohere_transcribe', 'primary', 'Cohere Transcribe 2', 'CT',
        '日语语音识别 · 自带字词时间', 'Windows · NVIDIA CUDA / CPU · 独立运行库', '预计下载 4.00 GiB',
        '2B 参数 · Apache-2.0 官方权重',
        'Cohere 在 2026 年 12 月发布的语音识别模型。这里目前只用于日语：可以做主力转写、文字复核，'
        '也可以只给已有文字配字词时间（字幕时间轴）。使用时请指定日语。没有说话人区分，不支持热词。'
        '本机实测显存峰值约 4.8 GB。首次下载会准备独立的 Python 3.12 与 Transformers 5 运行库。', (),
        logo_asset='cohere.png', icon_name='fa5s.microphone',
        extra_roles=('review', 'timeline'), install_keys=('cohere_transcribe',), download_key='cohere_transcribe',
        runtime_roles=('primary', 'review', 'timeline'), languages=('日语',), platforms=('win32-x86_64',),
        asr_capabilities=('ASR_TEXT', 'TIMESTAMP', 'ALIGNMENT'),
        recommended=True,  # 2026-12-08 (user): Cohere Transcribe 2（2B）标为推荐；Nano 不标
        adapter_bindings=(('primary', 'cohere_transcribe'), ('review', 'cohere_transcribe'),
                          ('timeline', 'cohere_aligner')),
    ),
    WorkshopModel(
        'cohere_transcribe_nano', 'primary', 'Cohere Transcribe 2 Nano', 'CN',
        '日语语音识别 · 轻量 · 自带字词时间', 'Windows · NVIDIA CUDA / CPU · 独立运行库', '预计下载 0.85 GiB',
        '0.45B 参数 · Apache-2.0 官方权重',
        'Cohere Transcribe 2 的轻量版：下载小、速度快，官方日语测试的错字率高于 2B 版。这里目前只用于日语：'
        '可以做主力转写、文字复核，也可以只给已有文字配字词时间（字幕时间轴）。使用时请指定日语。'
        '本机实测显存峰值约 1.6 GB。与 2B 版共用同一个独立运行库。', (),
        logo_asset='cohere.png', icon_name='fa5s.microphone',
        extra_roles=('review', 'timeline'), install_keys=('cohere_transcribe_nano',),
        download_key='cohere_transcribe_nano',
        runtime_roles=('primary', 'review', 'timeline'), languages=('日语',), platforms=('win32-x86_64',),
        asr_capabilities=('ASR_TEXT', 'TIMESTAMP', 'ALIGNMENT'),
        adapter_bindings=(('primary', 'cohere_transcribe_nano'), ('review', 'cohere_transcribe_nano'),
                          ('timeline', 'cohere_aligner_nano')),
    ),
    WorkshopModel('spark_asr_v2','api','Spark-ASR-2.0','S2',
        '讯飞原生 WSS · 中英听写 V2','在线 · AppID + APIKey + APISecret','不占本地空间',
        '协议接入；真实服务验证待完成',
        '单会话不超过 60 秒，长音频连续切块，动态修订替换。没有原生说话人能力；时间证据不足时由所选对齐模型补充。可保留已有字幕的说话人标签。',(),
        logo_asset='iflytek-spark.png', icon_name='mdi6.creation',
        api_preset='spark_asr_v2',asr_capabilities=('ASR_TEXT',),adapter_bindings=(('primary','api'),('review','api'))),
    # 2026-10-13: Qwen Cloud, the official international Qwen API (no workspace
    # host). 2026-10-28: audio goes to the provider's temporary space by default;
    # the user's own OSS is an explicit choice (it was required 2026-10-14..28, ADR 0112).
    # 2026-10-25: one card for both official sites, 千问AI平台 (中国站) and Qwen Cloud (国际站).
    WorkshopModel('qwen_cloud_filetrans','api','Qwen Audio 3.1','QC',
        '云端长文件 · 字级时间 · 0.1 元/小时','在线 · 千问AI平台或 Qwen Cloud 的 API Key','不占本地空间',
        '不需要显卡与本地模型；默认不用建 OSS',
        'Qwen 官方 API 的录音文件识别，分中国站千问AI平台（platform.qianwenai.com，服务在北京）与国际站 Qwen Cloud（home.qwencloud.com，服务在新加坡），在设置窗口顶部切换。Qwen-Audio-3.1 返回字/词级时间与说话人，Qwen3-ASR 返回字/词级时间（无说话人）。音频默认先传到服务商临时空间（48 小时后自动删除），不用建 OSS；也可以改用你自己的 OSS 私有存储（限时签名链接交给服务商，结果保存后删除）。长录音自动分段识别（区分说话人时每段不超过 2 小时，否则 12 小时）。两站的 Key 不能互换，也不能与阿里云百炼的互换。超时不会自动重新付费提交。',(),
        logo_asset='qwen.png',api_preset='qwen_cloud_filetrans',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),('review','api'))),
    WorkshopModel('qwen_audio_4','api','Qwen Audio 4','Q4',
        '云端 · 说话人或字级时间 · 0.72 元/小时','在线 · 千问AI平台、Qwen Cloud 或百炼的 API Key','不占本地空间',
        '不需要显卡与本地模型；不用建 OSS',
        'Qwen-Audio-4-ASR（qwen-audio-4-asr）：声音按安静处分段直接发送，每段不超过 5 分钟，多段同时识别后按原时间接回。支持语言指定、热词与上下文。默认区分说话人，这时服务商只给句子时间；关掉“区分说话人”就返回字级时间，但只记离麦克风近的人声，游戏角色台词和较远的人可能漏掉，要留下它们请打开“远距离收音”。千问AI平台、Qwen Cloud 和阿里云百炼的 Key 不能互换，已经填过的会直接沿用。',(),
        logo_asset='qwen.png',api_preset='qwen_audio_4',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),('review','api'))),
    WorkshopModel('qwen31_filetrans','api','阿里云百炼｜录音文件识别','QF',
        '长文件异步 · Qwen3-ASR 或 Qwen-Audio-3.1','在线 · 百炼 Key + API Host','不占本地空间',
        '不需要显卡；默认不用建 OSS',
        '同一个百炼 Key 下两个模型：Qwen3-ASR-Flash（字/词级时间，无说话人，不支持热词）与 Qwen-Audio-3.1（字/词级时间与说话人，支持热词）。长录音自动分段识别（区分说话人时每段不超过 2 小时，否则 12 小时）。音频默认先传到百炼临时空间（48 小时后自动删除），不用建 OSS；也可以改用你自己的 OSS 私有存储（限时签名链接交给百炼，结果成功保存后删除）。超时不会自动重新付费提交。',(),
        logo_asset='qwen.png',api_preset='qwen31_filetrans',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),('review','api'))),
    # 2026-10-13: cloud MOSS on the MOSI platform; independent of the local
    # "moss" card (no shared settings, key or job state).
    *(WorkshopModel(k, 'api', v.title, v.title[:2], v.summary, v.rate, '不占本地空间',
                    '不需要显卡', v.summary, (), api_preset=k,
                    asr_capabilities=('ASR_TEXT', 'TIMESTAMP') + (('DIARIZATION',) if v.speakers else ()),
                    adapter_bindings=(('primary', 'api'),)) for k, v in RECORDING_SERVICES.items()),
    WorkshopModel('mosi_moss_pro','api','MOSS Pro','MP',
        '云端多说话人 · 2 元/小时','在线 · 只需 MOSI API Key','不占本地空间',
        '不需要显卡与本地模型；句段级时间',
        'MOSI 平台的 moss-transcribe-diarize-pro：上传本次音频，返回文字、句段起止时间与说话人。单次最长 60 分钟，更长自动分段且各段说话人不合并。只有句段时间；需要按字剪辑时可再配本地对齐模型。按音频时长计费（官方价格页 ¥2.00/小时，2026-10-13 核对）。',(),
        logo_asset='openmoss.png',api_preset='mosi_moss_pro',asr_capabilities=('ASR_TEXT','TIMESTAMP','DIARIZATION'),adapter_bindings=(('primary','api'),),
        recommended=True),  # 2026-11-10: 主力转写首选推荐（免安装、不占显卡）
    WorkshopModel(
        "moss",
        "primary",
        "MOSS-Transcribe-Diarize",
        "MO",
        "中文长音频 · 说话人区分",
        "本地 · NVIDIA CUDA",
        "约 1.7 GB",
        "相对参考（官方未提供统一跨模型基准）：准确度优先",
        "适合中文长视频与多人内容，作为第一遍骨架保留完整语义，并提供稳定的说话人区分。",
        (("中文长音频", 88), ("多人区分", 82), ("运行速度", 61)),
        (),
        ("moss", "firered_vad", "speaker_embedding"),
        "moss",
        logo_asset="openmoss.png",
        icon_name="fa5s.wave-square",
        icon_color="#ffffff",
        icon_background="#6f8f63",
        languages=("中文",),
        recommended=True,  # 主力转写推荐
        asr_capabilities=("ASR_TEXT", "DIARIZATION"),
        adapter_bindings=(("primary", "moss"),),
    ),
    WorkshopModel(
        "firered",
        "timeline",
        "FireRedASR2-AED",
        "Fi",
        "中文与方言 · 可独立生成字幕",
        "本地 · NVIDIA CUDA",
        "约 4.4 GB",
        "相对参考（官方未提供统一跨模型基准）：时间轴优秀",
        "负责字级首尾边界，也可以单独生成中文与方言字幕。与 MOSS 组合时能明显改善时间轴。",
        (("字级时间轴", 93), ("中文方言", 85), ("运行速度", 69)),
        (),
        ("firered_aed",),
        "firered_aed",
        logo_asset="firered.png",
        icon_name="fa5s.fire",
        icon_color="#ffffff",
        icon_background="#e86659",
        languages=("中文", "方言"),
        recommended=True,  # 时间轴推荐
        asr_capabilities=("ASR_TEXT", "TIMESTAMP"),
        adapter_bindings=(("primary", "firered"), ("timeline", "local"), ("review", "firered")),
    ),
    # remaining models get languages too (see below)
    WorkshopModel(
        "qwen_local",
        "review",
        "Qwen3-ASR 1.7B",
        "Qw",
        "多语言 · 词汇与文字复核参考",
        "本地 · NVIDIA CUDA",
        "约 4.7 GB",
        "相对参考（官方未提供统一跨模型基准）：文字精度高",
        "多语言语音转写模型，可独立识别字幕；在组合流程中重新听音频，为每个片段提供独立文字与词汇证据。",
        (("文字精度", 92), ("多语言", 82), ("运行速度", 58)),
        (),
        ("qwen_asr",),
        "qwen_asr",
        logo_asset="qwen.png",
        icon_name="fa5s.magic",
        icon_color="#ffffff",
        icon_background="#7967d8",
        languages=("多语言",),
        recommended=True,  # 文字复核推荐（本地）
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "qwen_local"), ("review", "local")),
    ),
    WorkshopModel(
        "firered_llm",
        "primary",
        "FireRedASR2-LLM",
        "FL",
        "中文普通话 / 方言 / English · 高精度 LLM ASR",
        "本地 · 独立 FireRed LLM Runtime",
        "预计下载 17.57 GiB",
        "官方中文与方言精度突出 · 单段最多 40 秒",
        "8B+ Encoder-Adapter-LLM 模型。独立 Runtime 已通过 Windows CUDA 双 fixture 验证，可作为主力或文字复核。",
        (("准确度", 100), ("方言", 94), ("运行速度", 70)),
        (),
        ("firered_llm",),
        "firered_llm",
        runtime_available=True,
        runtime_roles=("primary", "review"),
        logo_asset="firered.png",
        icon_name="fa5s.fire",
        icon_color="#ffffff",
        icon_background="#b75f55",
        languages=("中文", "方言", "English"),
        asr_capabilities=("ASR_TEXT",),
        adapter_bindings=(("primary", "firered_llm"), ("review", "firered_llm")),
    ),
    WorkshopModel(
        "glm_asr_nano",
        "primary",
        "GLM-ASR-Nano-2512",
        "GL",
        "中文 / English / 粤语与方言 · 低音量鲁棒",
        "本地 · 独立 GLM Runtime",
        "预计下载 4.21 GiB",
        "1.5B 官方架构 · OpenASR 评测另列",
        "GLM 的轻量语音识别模型。使用独立 Python 3.12 与 Transformers 5 运行库，支持本地中文、粤语与英文转写。",
        (("准确度", 95), ("多语言", 88), ("运行速度", 90)),
        (),
        ("glm_asr_nano",),
        "glm_asr_nano",
        runtime_available=True,
        runtime_roles=('primary',),
        adapter_bindings=(('primary','glm_asr_nano'),),
        logo_asset="zai.png",
        icon_name="fa5s.wave-square",
        icon_color="#ffffff",
        icon_background="#477f72",
        languages=("中文", "粤语", "English", "17种语言"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
    ),
    WorkshopModel(
        "canary_qwen",
        "primary",
        "Canary-Qwen-2.5B",
        "NQ",
        "English ASR · 标点与大小写",
        "本地 · 独立 NVIDIA NeMo Runtime",
        "预计下载 4.77 GiB",
        "英语 OpenASR 榜单同表最佳（Mean WER 5.63% / RTFx 418）",
        "FastConformer + Qwen 的英文语音模型。自动准备独立 NeMo 运行库、模型和 tokenizer，并通过真实样本任务验证；不支持中文。",
        (("英文准确度", 97), ("英文速度", 100), ("多语言", 12)),
        (),
        ("canary_qwen", "canary_qwen_tokenizer"),
        "canary_qwen",
        runtime_available=True,
        runtime_roles=('primary',),
        adapter_bindings=(('primary','canary_qwen'),),
        logo_asset="nvidia.png",
        icon_name="fa5s.microchip",
        icon_color="#ffffff",
        icon_background="#6b8e3f",
        languages=("English",),
        asr_capabilities=("ASR_TEXT",),
    ),
    WorkshopModel(
        "omni_asr_llm_7b",
        "primary",
        "Omnilingual ASR LLM 7B",
        "Om",
        "1600+ 语言 · 高显存",
        "仅权重 · 原生 Windows 推理不支持",
        "预计下载 29.06 GiB",
        "超广语言覆盖 · 约 17 GiB BF16 显存",
        "Meta 的 7.8B 多语言 ASR。权重可校验下载，但上游 fairseq2 不支持原生 Windows，因此当前 Windows 版不能加载或推理。下载完成不会加入识别方案。",
        (("语言覆盖", 100), ("参考准确度", 92), ("运行速度", 25)),
        (),
        ("omni_asr_llm_7b",),
        "omni_asr_llm_7b",
        runtime_available=False,
        runtime_roles=(),
        logo_asset="meta.png",
        icon_name="fa5s.globe",
        icon_color="#ffffff",
        icon_background="#596f7c",
        languages=("1600+ 语言",),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
    ),
    WorkshopModel(
        "groq_api",
        "api",
        "Groq Whisper API",
        "Gq",
        "Whisper 云端加速 · OpenAI 转写协议",
        "在线 · 需 Groq API Key",
        "不占本地空间",
        "速度优先 · 支持短块复核",
        "使用 Groq 的 Whisper large-v3-turbo 转写接口，适合境外网络或已有 Groq 额度的用户。",
        (("运行速度", 96), ("多语言", 89), ("国内可达", 42)),
        api_preset="groq",
        logo_asset="groq.png",
        icon_name="fa5s.bolt",
        icon_color="#ffffff",
        icon_background="#d0774e",
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        "openai_api",
        "api",
        "OpenAI Transcribe API",
        "OA",
        "通用多语言 · 支持上下文提示",
        "在线 · 需 OpenAI API Key",
        "不占本地空间",
        "通用能力强 · 境外服务",
        "使用 OpenAI 音频转写接口作为独立文字复核来源，适合已有 OpenAI API 的用户。",
        (("多语言", 93), ("文字精度", 89), ("国内可达", 35)),
        api_preset="openai",
        logo_asset="openai.png",
        icon_name="fa5s.microphone",
        icon_color="#ffffff",
        icon_background="#3f6f65",
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        # 三十七轮：OpenRouter JSON input_audio + timestamp_granularities(word)
        # 字级时间戳通道（三十八轮起是 OpenRouter 唯一通道，旧 multipart 已删）。
        # 2026-10-25: there is no "MAI 2.1" (OpenRouter lists MAI-Transcribe 2
        # and 1.5); the card is MAI-Transcribe 2 again, configurable.
        # 2026-12-04 (user): MAI-Transcribe 2.5 (released 2026-12-03) is the
        # recommended 主力转写 and leads it; OpenRouter, Azure Speech and the
        # Vercel AI Gateway all run it (twobyteasr.providers.mai_transcribe).
        "mai_latest",
        "api",
        "MAI-Transcribe 2.5",
        "MA",
        "OpenRouter / Azure / Vercel · $0.10/小时",
        "在线 · OpenRouter、Azure Speech 或 Vercel AI Gateway 的 Key",
        "不占本地空间",
        "不需要显卡；字级时间、说话人分离",
        "微软 2026-12-03 发布的 MAI-Transcribe 2.5：65 种语言，自动识别语言并处理中英混说，返回字级时间并区分说话人，"
        "词库专名作为短语列表交给它。微软公布 FLEURS 64 种语言平均词错误率 4.5%（榜首）、中文会议转写与说话人联合评测第一，"
        "1 小时音频约 6 秒转完，$0.10 / 小时音频（公开预览）。可经 OpenRouter、Azure Speech（微软官方）或 Vercel AI Gateway 调用，"
        "在设置窗口顶部切换。",
        (),
        api_preset="openrouter_word",
        api_channels=("azure_speech_mai", "vercel_ai_gateway"),
        logo_asset="microsoft.png",
        icon_name="fa5b.microsoft",
        languages=("多语言",),
        recommended=True,  # 2026-12-04 (user): 主力转写首选推荐
        asr_capabilities=("ASR_TEXT", "TIMESTAMP", "DIARIZATION", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        "custom_asr_api",
        "api",
        "OpenAI 兼容 ASR",
        "API",
        "自定义模型、地址与密钥",
        "在线或自托管 · OpenAI 音频协议",
        "取决于服务商",
        "兼容入口 · 用户自定义",
        "可连接实现 /v1/audio/transcriptions 的第三方或自托管服务；模型名、URL 与 Key 均可配置。",
        (("灵活性", 96), ("兼容性", 82), ("易用性", 68)),
        api_preset="custom",
        icon_name="fa5s.code",
        languages=("多语言",),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "api"), ("review", "api")),
    ),
    WorkshopModel(
        "sensevoice",
        "primary",
        "SenseVoice Small",
        "SV",
        "中文/粤语/英语/日语/韩语 · CPU 也可运行",
        "本地 · ModelScope / FunASR",
        "约 0.9 GB",
        "文字复核已接入 · 主力骨架待接入",
        "非自回归多语言模型，支持情感与音频事件识别；现在可作为本地文字复核证据。作为独立主力时暂不提供 MOSS 的多人区分。",
        (("运行速度", 96), ("中文粤语", 88), ("硬件友好", 91)),
        ("review",),
        ("sensevoice",),
        "sensevoice",
        runtime_available=True,
        runtime_roles=("review",),
        logo_asset="modelscope.png",
        icon_name="fa5s.volume-up",
        icon_color="#ffffff",
        icon_background="#7566ce",
        languages=("中文", "粤语", "English", "日本語", "한국어"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "sensevoice"), ("review", "sensevoice")),
    ),
    WorkshopModel(
        "paraformer",
        "primary",
        "Paraformer Large",
        "Pa",
        "中文长音频 · 支持热词",
        "本地 · ModelScope / Hugging Face",
        "约 1.0 GB",
        "中文时间轴已接入 · 主力骨架待接入",
        "FunASR 中文非自回归模型，可组合 VAD、标点和热词；现在可替换 FireRed 提供中文时间戳。独立主力转写仍在适配。",
        (("中文识别", 88), ("运行速度", 91), ("热词支持", 94)),
        ("timeline",),
        ("paraformer",),
        "paraformer",
        runtime_available=True,
        runtime_roles=("timeline",),
        logo_asset="modelscope.png",
        icon_name="fa5s.align-left",
        icon_color="#ffffff",
        icon_background="#438c9c",
        languages=("中文",),
        asr_capabilities=("ASR_TEXT", "TIMESTAMP"),
        adapter_bindings=(("primary", "paraformer"), ("timeline", "paraformer")),
    ),
    WorkshopModel(
        "whisper",
        "primary",
        "Whisper large-v3-turbo",
        "Wh",
        "多语言 · 通用内容",
        "本地",
        "约 1.6 GB",
        "多语种复核已接入 · 主力骨架待接入",
        "通用多语言模型，现在可替换 Qwen 提供独立文字复核证据；作为主力转写时暂不提供 MOSS 的多人说话人骨架。",
        (("多语言", 91), ("兼容性", 88), ("运行速度", 73)),
        ("timeline", "review"),
        ("whisper_turbo",),
        "whisper_turbo",
        runtime_available=True,
        runtime_roles=("timeline", "review"),
        logo_asset="openai.png",
        icon_name="fa5s.microphone",
        icon_color="#ffffff",
        icon_background="#3d4549",
        languages=("多语言",),
        asr_capabilities=("ASR_TEXT", "TIMESTAMP", "LANGUAGE_ID"),
        adapter_bindings=(
            ("primary", "whisper_turbo"),
            ("timeline", "whisper_turbo"),
            ("review", "whisper_turbo"),
        ),
    ),
    WorkshopModel(
        "qwen_aligner",
        "timeline",
        "Qwen3 对齐 · Ultra",
        "Qa",
        "11 种语言 · 字/词级强制对齐",
        "本地 · NVIDIA CUDA 或 CPU（较慢）",
        "约 1.8 GB",
        "本地字词时间戳 · 已接入",
        "根据识别后的原文测量字词时间，支持多语言字幕。Ultra 为 Qwen 对齐入口的基础实现；模型验证通过后才升级，旧工程不会自动改写。",
        (),
        (),
        ("qwen_ultra_aligner",),
        "qwen_ultra_aligner",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.magic",
        icon_color="#ffffff",
        icon_background="#8a78df",
        languages=("多语言", "11种"),
        recommended=True,  # 2026-11-11 (user): Qwen3 0.6B 对齐也是时间轴推荐
        asr_capabilities=("ALIGNMENT",),
        adapter_bindings=(("timeline", "qwen_aligner"),),
    ),
    # 2026-10-19: Montreal Forced Aligner, an experimental 字幕时间轴 for Chinese
    # and Japanese (recognition/mfa_aligner.py; own conda runtime, Windows only).
    WorkshopModel(
        "mfa_aligner",
        "timeline",
        "Montreal Forced Aligner（实验）",
        "MF",
        "中文 / 日语 · 字词级强制对齐 · 实验",
        "本地 · CPU · 独立运行环境",
        "约 2.2 GB",
        "实验选项 · 已接入",
        "经典的 Kaldi 强制对齐工具（MFA 3.4.3 与官方 2026-10 新模型），按已有文字给中文逐字、日语逐词的时间。"
        "在中文游戏解说上与 Qwen3 对齐器结果几乎一致；日语动画里两者各有对错，遇到词典外的人名、拟声词容易放错位置。"
        "只用 CPU，英语等其他语言仍由 Qwen3 对齐。首次下载会准备独立的 MFA 运行环境（约 340 MB 下载，安装后约 1.9 GB）。",
        (("字词对齐", 80), ("中文", 86), ("运行速度", 70)),
        (),
        ("mfa_aligner", "mfa_aligner_ja"),
        "mfa_aligner",
        runtime_available=True,
        logo_asset="mfa.svg",
        icon_name="fa5s.align-left",
        icon_color="#ffffff",
        icon_background="#4f7f6f",
        languages=("中文", "日本語"),
        asr_capabilities=("ALIGNMENT",),
        adapter_bindings=(("timeline", "mfa_aligner"),),
        platforms=("win32-x86_64",),
    ),
    WorkshopModel(
        "mlx_qwen3_asr_0_6b",
        "primary",
        "Qwen3-ASR 0.6B（Apple Silicon）",
        "Qm",
        "M 系列芯片 Mac 本地识别 · 不需要 NVIDIA",
        "本地 · Apple Silicon（MLX）",
        "约 1.0 GB",
        "社区 MLX 移植 · 兔白尚未在真 Mac 上验收",
        "Qwen3-ASR 0.6B 的 MLX 8-bit 版本（mlx-community），在 M 系列芯片的 Mac 上本地识别，不上传音频。它按语音段给出文字，不给字词时间，也不区分说话人；需要字词时间时，请同时安装“Qwen3 对齐模型（Apple Silicon）”。",
        (("运行速度", 86), ("文字精度", 74), ("硬件友好", 92)),
        (),
        ("mlx_qwen3_asr_0_6b",),
        "mlx_qwen3_asr_0_6b",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.microchip",
        icon_color="#ffffff",
        icon_background="#6f63c9",
        languages=("多语言", "中文", "日本語"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "mlx_qwen3_asr"),),
        platforms=("darwin-arm64",),
    ),
    WorkshopModel(
        "mlx_qwen3_asr_1_7b",
        "primary",
        "Qwen3-ASR 1.7B（Apple Silicon）",
        "QM",
        "M 系列芯片 Mac 本地识别 · 更准、更慢",
        "本地 · Apple Silicon（MLX）",
        "约 2.5 GB",
        "社区 MLX 移植 · 兔白尚未在真 Mac 上验收",
        "Qwen3-ASR 1.7B 的 MLX 8-bit 版本（mlx-community），比 0.6B 更准但更慢、占用更多内存。只按语音段给文字，不给字词时间，不区分说话人。",
        (("运行速度", 70), ("文字精度", 84), ("硬件友好", 80)),
        (),
        ("mlx_qwen3_asr_1_7b",),
        "mlx_qwen3_asr_1_7b",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.microchip",
        icon_color="#ffffff",
        icon_background="#5a4fb8",
        languages=("多语言", "中文", "日本語"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "mlx_qwen3_asr_1_7b"),),
        platforms=("darwin-arm64",),
    ),
    WorkshopModel(
        "mlx_qwen_aligner",
        "timeline",
        "Qwen3 对齐模型（Apple Silicon）",
        "Qa",
        "字/词级强制对齐 · 不是语音识别模型",
        "本地 · Apple Silicon（MLX）",
        "约 1.3 GB",
        "回执与 CUDA/CPU 版相同 · 尚未在真 Mac 上验收",
        "Qwen3-ForcedAligner 0.6B 的 MLX 8-bit 版本：只给已有文字（本地或云端识别的结果）配上字/词时间，它本身不会把语音转成文字。对齐在本机进行，不上传音频。",
        (("字词对齐", 92), ("多语言", 76), ("硬件友好", 90)),
        (),
        ("mlx_qwen_aligner",),
        "mlx_qwen_aligner",
        runtime_available=True,
        logo_asset="qwen.png",
        icon_name="fa5s.magic",
        icon_color="#ffffff",
        icon_background="#8a78df",
        languages=("多语言", "11种"),
        recommended=True,  # 2026-11-11 (user): Qwen3 0.6B 对齐也是时间轴推荐
        asr_capabilities=("ALIGNMENT",),
        adapter_bindings=(("timeline", "mlx_qwen_aligner"),),
        platforms=("darwin-arm64",),
    ),
    WorkshopModel(
        "funasr_nano",
        "primary",
        "Fun-ASR Nano 2512",
        "Fu",
        "多语言与中文方言 · LLM 驱动",
        "本地 · ModelScope / Hugging Face",
        "约 2.4 GB",
        "中文方言复核已接入 · 主力骨架待接入",
        "FunAudioLLM 的多语言识别模型，覆盖中文方言与多语种；现在可作为独立文字复核证据，主力多人骨架仍在适配。",
        (("中文方言", 92), ("多语言", 86), ("运行速度", 68)),
        ("review",),
        ("funasr_nano",),
        "funasr_nano",
        runtime_available=True,
        runtime_roles=("review",),
        logo_asset="modelscope.png",
        icon_name="fa5s.wave-square",
        icon_color="#ffffff",
        icon_background="#4c9a8c",
        languages=("多语言", "中文方言"),
        asr_capabilities=("ASR_TEXT", "LANGUAGE_ID"),
        adapter_bindings=(("primary", "funasr_nano"), ("review", "funasr_nano")),
    ),
)


ROLE_CAPABILITY_REQUIREMENTS = {
    'speaker': (('DIARIZATION',),),
    "primary": (("ASR_TEXT",),),
    "review": (("ASR_TEXT",),),
    "timeline": (("TIMESTAMP",), ("ALIGNMENT",)),
}


def _capability_supports_role(capabilities: tuple[str, ...], role: str) -> bool:
    available = set(capabilities)
    alternatives = ROLE_CAPABILITY_REQUIREMENTS.get(role, ())
    return any(set(requirement) <= available for requirement in alternatives)


def _adapter_backend(model: WorkshopModel, role: str) -> str | None:
    return dict(model.adapter_bindings).get(role)


def model_for_backend(role: str, backend: str, provider: str = "") -> WorkshopModel | None:
    """The catalog model a saved role backend runs (``api``: the provider's card)."""
    if role=='timeline':
        from ..recognition.qwen_family import canonical_backend
        backend=canonical_backend(backend)
    for candidate in MODELS:
        if _adapter_backend(candidate, role) != backend:
            continue
        if backend == "api" and provider not in api_presets_of(candidate):
            continue
        return candidate
    return None


def model_role_line(model: WorkshopModel, role: str):
    """The home card line under the model name (2026-10-18).

    Its languages and what it does in this role, from the catalog: the card
    used to say "中文多人转写与说话人区分" whatever was chosen, although MOSS,
    for one, transcribes 50+ languages.
    """
    from .model_languages import language_support
    capabilities = set(model.asr_capabilities)
    if role == "timeline":
        task = "字/词级对齐" if "ALIGNMENT" in capabilities else "识别并给出字词时间"
    elif role == "review":
        task = "独立复核错词"
    else:
        task = "转写并区分说话人" if "DIARIZATION" in capabilities else "语音转写"
    summary = (language_support(model.key) or {}).get("summary")
    return tr("{languages} · {task}", languages=tr(summary), task=tr(task)) if summary else tr(task)


MLX_DOWNLOAD_KEYS = frozenset({"mlx_qwen3_asr_0_6b", "mlx_qwen3_asr_1_7b", "mlx_qwen_aligner"})
# MOSS / FireRed on the Apple GPU (2026-10-14): prepared by
# macos_model_prepare.prepare_local; an Intel Mac has no Apple GPU.
MAC_GPU_DOWNLOAD_KEYS = frozenset({"moss", "firered_aed"})
MAC_GPU_INSTALL_KEYS = frozenset({"moss", "firered_vad", "speaker_embedding", "firered_aed"})
MAC_GPU_MODE = "本地 · Apple 芯片 GPU（MPS）· 建议 16 GB 以上内存"


def model_mode_text(model: WorkshopModel) -> str:
    """How the model runs on this computer (the Windows text stays as written)."""
    if sys.platform == 'darwin' and model.download_key in MAC_GPU_DOWNLOAD_KEYS:
        return MAC_GPU_MODE
    return model.mode


def _host_platform_tag() -> str:
    import platform
    machine = platform.machine().lower()
    return f"{sys.platform}-{ {'aarch64': 'arm64', 'amd64': 'x86_64'}.get(machine, machine) }"


def model_platform_available(model: WorkshopModel) -> bool:
    """Keep platform-only builds out of the host's model choices."""
    if sys.platform == 'darwin' and model.download_key in (MLX_DOWNLOAD_KEYS | MAC_GPU_INSTALL_KEYS | {'sensevoice'}):
        from ..system.macos_compatibility import compatibility_problem
        role = 'mlx' if model.download_key in MLX_DOWNLOAD_KEYS else 'moss' if model.download_key == 'moss' else 'main'
        if compatibility_problem(role, system=sys.platform):
            return False
    return not model.platforms or _host_platform_tag() in model.platforms


def _local_timeline_supported(model: WorkshopModel) -> bool:
    """Timestamp output alone does not make a standalone timeline adapter.

    The timeline runs locally. Japanese CTC is an existing local helper within
    that stage, with its own parent-aligner check rather than a backend binding.
    """
    backend = _adapter_backend(model, "timeline")
    return bool(
        not model_is_online(model)
        and model.available
        and model.runtime_available
        and model.download_key
        and model.install_keys
        and _capability_supports_role(model.asr_capabilities, "timeline")
        and ((backend and backend not in {"api", "off"})
)
    )


def _model_roles(model: WorkshopModel) -> tuple[str, ...]:
    return tuple(
        role
        for role in ("primary", "timeline", "review")
        if _capability_supports_role(model.asr_capabilities, role)
        and (role != "timeline" or _local_timeline_supported(model))
    )


# 2026-12-04 (user): MAI-Transcribe 2.5 joins MOSS Pro in 主力转写 and leads it.
_PRIMARY_TAB_API_MODELS = frozenset({"mai_latest", "mosi_moss_pro", "qwen_audio_4", *RECORDING_SERVICES})


def api_presets_of(model) -> tuple[str, ...]:
    """Every ASR preset that runs this card's model (its own first)."""
    if not getattr(model, "api_preset", None):
        return ()
    return tuple(dict.fromkeys((model.api_preset, *getattr(model, "api_channels", ()))))


def card_api_preset(model, models: dict | None = None) -> str:
    """The preset this card acts on: the saved provider when it is one of its channels."""
    presets = api_presets_of(model)
    saved = str((models or {}).get("qwen_asr_api_provider", "") or "")
    return saved if saved in presets else (presets[0] if presets else "")


def _browser_groups(model: WorkshopModel) -> tuple[str, ...]:
    """Browse tabs include recommended MOSS Pro in primary and all APIs in API.

    _model_roles keeps API models for primary/review, while the independent
    timeline requires local execution support. The browser tabs are a deployment-mode
    grouping: API cards used to leak into 主力转写/文字复核 via capability
    derivation while the 在线 API tab stayed empty because nothing ever
    produced the "api" role (三十二轮用户实录）。
    """

    if model.api_preset:
        # 2026-11-10 (user): MOSS Pro 云端 is the recommended 主力转写 and also
        # leads that tab; other API cards stay in 「在线 API」 only.
        if model.key in _PRIMARY_TAB_API_MODELS:
            return ("primary", "api")
        return ("api",)
    return _model_roles(model)


def _api_combo_label(models: dict) -> tuple[str, bool]:
    """当前 API 组合标签：服务商 · 模型（三十三轮：在线 API 要能看出当前用的谁）。"""

    from ..app.ui import ASR_API_PRESETS
    from ..providers.llm_config import read_asr_api_key

    provider = str(models.get("qwen_asr_api_provider", "qwen31_filetrans") or "qwen31_filetrans")
    model_id = str(models.get("qwen_asr_api_model", "") or "")
    preset = ASR_API_PRESETS.get(provider, {})
    # 组合卡窄列：短服务商名 + 模型 id 最后一段（microsoft/mai-transcribe-2 →
    # OpenRouter · mai-transcribe-2），完整形态在 api tab 副标题显示。
    label = translate(str(preset.get("short") or preset.get("label") or provider), current_language())
    ready = bool(read_asr_api_key(provider, str(models.get("qwen_asr_api_url", "") or ""))[0])
    short_model = model_id.rsplit("/", 1)[-1]
    text = f"{label} · {short_model}" if short_model else label
    return (text[:30] + "…") if len(text) > 32 else text, ready


def _runtime_role_available(model: WorkshopModel, role: str) -> bool:
    return bool(
        model.runtime_available
        and _capability_supports_role(model.asr_capabilities, role)
        and _adapter_backend(model, role)
        and (role != "timeline" or _local_timeline_supported(model))
    )


# 2026-11-11 (workshop design A): model rows line up under one list header.
WORKSHOP_MONOGRAM = 46
WORKSHOP_COLUMN_SPACING = 12
# 2026-11-13: ten languages in a 5 x 2 grid (was six in 3 x 2), using the
# room the description column left empty.
WORKSHOP_LANGUAGE_GRID_COLUMNS = 5
WORKSHOP_LANGUAGE_COLUMN = 300
# A narrower list (small window, high zoom) keeps the six main languages in
# 3 x 2, as before, so the name column is not squeezed.
WORKSHOP_LANGUAGE_COLUMN_NARROW = 196
WORKSHOP_WIDE_LANGUAGES_MIN = 940
WORKSHOP_METRIC_COLUMN = 96
WORKSHOP_METRIC_SPACING = 10
WORKSHOP_ACTION_COLUMN = 96


def _stars(score: int) -> str:
    """Kept for compatibility tests. Visible cards use RatingBar, not black dots."""
    clamped = max(1, min(int(score), 5))
    return "●" * clamped + "○" * (5 - clamped)


CANONICAL_MODEL_ORDER = (
    'mai_latest',  # 2026-12-04 (user): MAI-Transcribe 2.5 is the first card in 主力转写 and 在线 API
    'mosi_moss_pro',  # 2026-11-10: first card in 主力转写 and 在线 API
    *RECORDING_SERVICES,
    'qwen_audio_4','qwen_cloud_filetrans','spark_asr_v2','qwen31_filetrans',
    "moss",
    "firered",
    "qwen_local",
    "firered_llm",
    "glm_asr_nano",
    "canary_qwen",
    "omni_asr_llm_7b",
    "sensevoice",
    "haas_ja",
    "cohere_transcribe",
    "cohere_transcribe_nano",
    "paraformer",
    "whisper",
    "funasr_nano",
    "qwen_aligner",
    "qwen_ultra_aligner",
    "qwen_ultra_head",
    "mfa_aligner",
    "mlx_qwen3_asr_0_6b",
    "mlx_qwen3_asr_1_7b",
    "mlx_qwen_aligner",
    "groq_api",
    "openai_api",
    "custom_asr_api",
)

_SCENE_COPY = {key: copy.summary for key, copy in MODEL_COPY.items()}

_RATING_WORDS = {1: "低", 2: "偏低", 3: "中", 4: "高", 5: "很高"}
_RATING_WORDS_EN = {1: "low", 2: "below average", 3: "medium", 4: "high", 5: "very high"}


# Structured technical notes are intentionally concise and conservative.  The
# model card stays newcomer-friendly; this data powers the opt-in detail panel
# with operating constraints and the role each model actually plays here.
_TECHNICAL_PROFILES = {
    "moss": {
        "purpose": "中文长音频的第一遍转写与说话人区分。",
        "strengths": "先保留完整语义，再向后续时间轴与文字复核提供稳定骨架。",
        "limits": "需要 NVIDIA CUDA；说话人标签是区分依据，不等同于自动识别真实姓名。",
        "io": "输入本地音频；输出初稿文本、分段和说话人证据。",
        "source": "2ByteASR 内置 MOSS 转写与说话人工作进程。",
        "url": "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize",
        "official": {
            "developer": "OpenMOSS",
            "series": "MOSS-Transcribe-Diarize",
            "params": "0.9B（端到端长音频多说话人模型）",
            "languages": ["中文"],
            "repo": "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize",
        },
        "capabilities": ["长音频", "说话人区分", "时间戳", "事件感知"],
        "benchmarks": [
            # Traceable from MOSS-Audio Technical Report (arXiv) Table 5 dataset-level CER.
            # We record as "reported CER on internal long-form multi-speaker sets" with conditions.
            {"metric": "CER", "value": "按 MOSS-Audio 技术报告 Table 5 在特定长音频/多说话人集合上报告", "dataset": "内部长音频多说话人集合", "condition": "端到端联合建模（转写+说话人+事件）", "hardware": "官方测试环境", "source": "https://github.com/OpenMOSS/MOSS-Transcribe-Diarize"},
        ],
        "resources": "官方未提供统一硬件需求（2ByteASR 要求 NVIDIA CUDA）",
        "twobyte": {
            "position": "主力转写",
            "reason": "中文长音频 + 说话人区分，适合作为第一遍主力转写保留完整语义骨架。",
        },
    },
    "firered": {
        "purpose": "中文/方言语音识别与细粒度时间轴。",
        "strengths": "擅长补足字词首尾边界，适合作为 MOSS 初稿之后的时间轴阶段。",
        "limits": "本机运行需要 CUDA；时间戳质量仍会受原始音频、多人重叠说话影响。",
        "io": "输入音频；输出识别文字与可用于字幕切分的时间边界。",
        "source": "FireRedASR 官方项目。",
        "url": "https://github.com/FireRedTeam/FireRedASR",
        "hf": "https://huggingface.co/FireRedTeam/FireRedASR2-AED",
        "official": {
            "developer": "FireRedTeam",
            "series": "FireRedASR / FireRedASR2-AED",
            "params": "AED 模型（工业级全流程 ASR）",
            "languages": ["中文", "方言", "English"],
            "repo": "https://github.com/FireRedTeam/FireRedASR",
        },
        "capabilities": ["时间戳", "长音频", "方言", "歌词识别"],
        "benchmarks": [
            # FireRedTeam GitHub claims new SOTA on public Mandarin ASR benchmarks.
            # No exact CER numbers in primary README; record the SOTA claim with conditions.
            {"metric": "SOTA claim", "value": "公开 Mandarin ASR benchmarks 新 SOTA", "dataset": "公开中文 ASR benchmark", "condition": "官方报告（Mandarin ASR）", "hardware": "官方测试环境", "source": "https://github.com/FireRedTeam/FireRedASR"}
        ],
        "resources": "官方未提供统一硬件需求（2ByteASR 要求 NVIDIA CUDA 用于本地）",
        "twobyte": {
            "position": "字幕时间轴",
            "reason": "时间边界能力更适合第二阶段字幕时间轴。",
        },
    },
    "qwen_local": {
        "purpose": "多语言文字复核与术语证据补充。",
        "strengths": "对专名、多语言片段和文字差异提供第二路本地参考。",
        "limits": "下载体积与显存占用较高；它在本项目中是复核角色，不替代完整任务流程。",
        "io": "输入已分段的音频/文本上下文；输出文字候选和复核证据。",
        "source": "Qwen3-ASR 官方发布版本与 2ByteASR 本地适配。",
        "url": "https://github.com/QwenLM/Qwen3-ASR",
        "hf": "https://huggingface.co/Qwen/Qwen3-ASR-1.7B",
        "official": {
            "developer": "Qwen Team / Alibaba",
            "series": "Qwen3-ASR",
            "params": "1.7B",
            "languages": ["多语言"],
            "repo": "https://github.com/QwenLM/Qwen3-ASR",
        },
        "capabilities": ["多语言", "文字精度"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（本地运行需要 CUDA，较高显存）",
        "twobyte": {
            "position": "文字复核",
            "reason": "文字准确度与专名复核能力适合作为第三阶段复核。",
        },
    },
    "sensevoice": {
        "purpose": "轻量多语言语音识别与文字复核。",
        "strengths": "CPU 也可使用，对中文、粤语和常见多语种较友好。",
        "limits": "当前不提供 MOSS 的多人说话人骨架；更适合做独立文字证据。",
        "io": "输入音频；输出多语言文字结果及可选事件/情感信息。",
        "source": "FunAudioLLM SenseVoice 官方项目。",
        "url": "https://github.com/FunAudioLLM/SenseVoice",
        "hf": "https://huggingface.co/FunAudioLLM/SenseVoiceSmall",
        "official": {
            "developer": "FunAudioLLM (Alibaba)",
            "series": "SenseVoiceSmall",
            "params": "Small",
            "languages": ["中文", "粤语", "English", "日本語", "한국어"],
            "repo": "https://github.com/FunAudioLLM/SenseVoice",
        },
        "capabilities": ["多语言", "LID", "情感", "音频事件"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（轻量，可 CPU）",
    },
    "paraformer": {
        "purpose": "中文长音频识别与轻量时间轴后端。",
        "strengths": "非自回归路线、支持热词，可与 VAD/标点组件配合，速度取向明显。",
        "limits": "当前 2ByteASR 将它用于时间轴角色；主力多人转写仍以 MOSS 为准。",
        "io": "输入音频与可选热词；输出中文文字和后端提供的时间信息。",
        "source": "ModelScope FunASR 官方项目。",
        "url": "https://github.com/modelscope/FunASR",
        "modelscope": "https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/summary",
        "official": {
            "developer": "FunASR / ModelScope",
            "series": "Paraformer Large",
            "params": "Large",
            "languages": ["中文"],
            "repo": "https://github.com/modelscope/FunASR",
        },
        "capabilities": ["热词", "时间戳", "长音频"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（轻量本地部署友好）",
    },
    "whisper": {
        "purpose": "通用多语言语音转写与复核。",
        "strengths": "语言覆盖广，适合混合语种或非中文内容提供第二路证据。",
        "limits": "不包含 MOSS 的说话人区分；不同硬件上的速度差异较大。",
        "io": "输入音频；输出转写文字和片段级时间信息。",
        "source": "OpenAI Whisper 官方项目。",
        "url": "https://github.com/openai/whisper",
        "official": {
            "developer": "OpenAI",
            "series": "Whisper large-v3-turbo",
            "params": "large-v3-turbo",
            "languages": ["多语言"],
            "repo": "https://github.com/openai/whisper",
        },
        "capabilities": ["多语言", "时间戳"],
        "benchmarks": [],
        "resources": "官方未提供统一硬件需求（本地部署需 GPU 加速效果佳）",
    },
    "qwen_aligner": {
        "purpose": "根据已有文字生成字级或词级强制对齐时间轴。",
        "strengths": "适合已有可靠初稿时精修字幕边界，并支持多语种对齐。",
        "limits": "它不是从零转写模型；需要已有文字。没有 NVIDIA CUDA 时用 CPU 运行，较慢。",
        "io": "输入音频加已有文本；输出字/词与音频时间边界的对齐结果。",
        "source": "Qwen3-ForcedAligner 官方模型卡。",
        "url": "https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B",
    },
    "funasr_nano": {
        "purpose": "中文方言与多语种的本地文字复核。",
        "strengths": "覆盖中文方言与多语种，可为已有主流程补充文本证据。",
        "limits": "当前在 2ByteASR 中不是多人主力骨架；性能取决于本机设备与音频条件。",
        "io": "输入音频；输出多语种文字结果，供复核阶段使用。",
        "source": "FunAudioLLM Fun-ASR 官方项目。",
        "url": "https://github.com/FunAudioLLM/Fun-ASR",
    },
}

_TECHNICAL_PROFILES_EN = {
    "moss": {
        "purpose": "First-pass transcription and speaker separation for long Chinese audio.",
        "strengths": "Keeps a complete semantic backbone for later timeline and text-review stages.",
        "limits": "Requires NVIDIA CUDA. Speaker labels distinguish voices; they do not identify real people.",
        "io": "Input: local audio. Output: draft transcript, segments and speaker evidence.",
        "source": "2ByteASR's bundled MOSS transcription and speaker worker.",
        "url": "https://github.com/OpenMOSS/MOSS-Audio",
        "official": {
            "developer": "OpenMOSS / 2ByteASR integration",
            "series": "MOSS-Audio transcription + diarization worker",
            "params": "Packaged worker (no single public checkpoint)",
            "languages": ["Chinese"],
            "repo": "https://github.com/OpenMOSS/MOSS-Audio",
        },
        "capabilities": ["Long audio", "Speaker separation"],
        "benchmarks": [],
        "resources": "Official uniform hardware requirements not published (2ByteASR requires NVIDIA CUDA)",
    },
    "firered": {
        "purpose": "Chinese / dialect recognition with fine-grained subtitle timing.",
        "strengths": "Improves word-boundary timing after a MOSS draft.",
        "limits": "Local use requires CUDA; timestamp quality still depends on the audio and overlapping speakers.",
        "io": "Input: audio. Output: recognized text and subtitle-ready time boundaries.",
        "source": "FireRedASR official project.",
        "url": "https://github.com/FireRedTeam/FireRedASR",
        "hf": "https://huggingface.co/FireRedTeam/FireRedASR2-AED",
        "official": {
            "developer": "FireRedTeam",
            "series": "FireRedASR / FireRedASR2-AED",
            "params": "AED",
            "languages": ["Chinese", "Dialects", "English"],
            "repo": "https://github.com/FireRedTeam/FireRedASR",
        },
        "capabilities": ["Timestamp", "Long audio", "Dialect", "Lyrics"],
        "benchmarks": [
            {"metric": "SOTA", "value": "New SOTA on public Mandarin ASR benchmarks", "dataset": "Public Mandarin ASR", "condition": "Official report", "hardware": "Official test env"}
        ],
        "resources": "Official hardware requirements not uniformly published (2ByteASR uses CUDA locally)",
    },
    "qwen_local": {
        "purpose": "Multilingual text review and terminology evidence.",
        "strengths": "Offers a second local reference for named entities, multilingual clips and wording differences.",
        "limits": "Needs a large download and GPU memory; it is a review role here, not a replacement for the full workflow.",
        "io": "Input: segmented audio / text context. Output: text candidates and review evidence.",
        "source": "Qwen3-ASR official release with the 2ByteASR local adapter.",
        "url": "https://github.com/QwenLM/Qwen3-ASR",
        "hf": "https://huggingface.co/Qwen/Qwen3-ASR-1.7B",
        "official": {
            "developer": "Qwen Team / Alibaba",
            "series": "Qwen3-ASR",
            "params": "1.7B",
            "languages": ["Multilingual"],
            "repo": "https://github.com/QwenLM/Qwen3-ASR",
        },
        "capabilities": ["Multilingual", "Text precision"],
        "benchmarks": [],
        "resources": "Official hardware requirements not uniformly published (local needs CUDA, higher VRAM)",
    },
    "sensevoice": {
        "purpose": "Lightweight multilingual recognition and text review.",
        "strengths": "Can run on CPU and works well for Chinese, Cantonese and common languages.",
        "limits": "Does not provide MOSS's multi-speaker backbone; best used as independent text evidence.",
        "io": "Input: audio. Output: multilingual text plus optional event / emotion signals.",
        "source": "FunAudioLLM SenseVoice official project.",
        "url": "https://github.com/FunAudioLLM/SenseVoice",
        "hf": "https://huggingface.co/FunAudioLLM/SenseVoiceSmall",
        "official": {
            "developer": "FunAudioLLM (Alibaba)",
            "series": "SenseVoiceSmall",
            "params": "Small",
            "languages": ["Chinese", "Cantonese", "English", "Japanese", "Korean"],
            "repo": "https://github.com/FunAudioLLM/SenseVoice",
        },
        "capabilities": ["Multilingual", "LID", "Emotion", "Audio event"],
        "benchmarks": [],
        "resources": "Official uniform hardware requirements not published (lightweight, CPU-capable)",
    },
    "paraformer": {
        "purpose": "Chinese long-audio recognition and a lightweight timeline backend.",
        "strengths": "Non-autoregressive design with hot-word support; pairs with VAD and punctuation components and favors speed.",
        "limits": "2ByteASR currently uses it for the timeline role; MOSS remains the reference for primary multi-speaker transcription.",
        "io": "Input: audio plus optional hot words. Output: Chinese text and backend timing information.",
        "source": "ModelScope FunASR official project.",
        "url": "https://github.com/modelscope/FunASR",
        "modelscope": "https://modelscope.cn/models/iic/speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch/summary",
        "official": {
            "developer": "FunASR / ModelScope",
            "series": "Paraformer Large",
            "params": "Large",
            "languages": ["Chinese"],
            "repo": "https://github.com/modelscope/FunASR",
        },
        "capabilities": ["Hotword", "Timestamp", "Long audio"],
        "benchmarks": [],
        "resources": "Official uniform hardware requirements not published (lightweight-friendly local deploy)",
    },
    "whisper": {
        "purpose": "General multilingual transcription and review.",
        "strengths": "Broad language coverage makes it useful as a second source for mixed-language content.",
        "limits": "No MOSS-style speaker separation; speed varies notably by hardware.",
        "io": "Input: audio. Output: transcription text and segment-level timing.",
        "source": "OpenAI Whisper official project.",
    },
    "qwen_aligner": {
        "purpose": "Character- or word-level forced alignment from existing text.",
        "strengths": "Refines subtitle boundaries when a reliable draft already exists and supports multilingual alignment.",
        "limits": "It is not a from-scratch transcriber: existing text is required. Without NVIDIA CUDA it runs on the CPU, more slowly.",
        "io": "Input: audio plus existing text. Output: character / word alignment time boundaries.",
        "source": "Qwen3-ForcedAligner official model card.",
    },
    "funasr_nano": {
        "purpose": "Local text review for Chinese dialects and multiple languages.",
        "strengths": "Covers Chinese dialects and multilingual content, adding evidence to an existing pipeline.",
        "limits": "It is not the multi-speaker primary backbone in 2ByteASR; performance depends on the machine and audio conditions.",
        "io": "Input: audio. Output: multilingual text for the review stage.",
        "source": "FunAudioLLM Fun-ASR official project.",
    },
}


def model_scene(model: WorkshopModel) -> str:
    source = _SCENE_COPY.get(model.key, model.summary)
    return translate(source, current_language())


def model_metric_scene(model: WorkshopModel, scene: str) -> str:
    task = task_for(model.asr_capabilities, model.model_type)
    if task.metric_scope:
        return task.metric_scope
    # An English-only checkpoint's published English evidence is useful even
    # when the surrounding catalog is set to Chinese; never relabel it Chinese.
    if model.languages == ("English",) and scene.startswith("zh"):
        return "en"
    return scene


def model_task_badges(model: WorkshopModel) -> tuple[str, ...]:
    task = task_for(model.asr_capabilities, model.model_type)
    copy = MODEL_COPY.get(model.key, ModelCopy(model.summary))
    badges = [task.label]
    if task.requires_text:
        badges.append("需要已有文本")
    if task.standalone_asr and "DIARIZATION" in model.asr_capabilities:
        badges.append("说话人")
    badges.extend(copy.advantages)
    # Languages have their own badge row (model_language_badges, 2026-10-18).
    badges.append("在线 API" if model.api_preset else "本地")
    return tuple(ui_literal(text, current_language()) for text in dict.fromkeys(badges))[:5]


def model_workflow(model: WorkshopModel) -> str:
    task = task_for(model.asr_capabilities, model.model_type)
    copy = MODEL_COPY.get(model.key, ModelCopy(model.summary))
    operation, output = task.operation, task.output
    if task.standalone_asr:
        if "TIMESTAMP" in model.asr_capabilities:
            output += " + 时间轴"
        if "DIARIZATION" in model.asr_capabilities:
            operation = "转写 + 说话人分析"
            output += " + 说话人标签"
    lines = [f"{translate(task.input, current_language())} → {translate(operation, current_language())} → {translate(output, current_language())}"]
    lines.append("可独立转写" if task.standalone_asr else "不能独立转写")
    if copy.best_for:
        lines.append(tr("适合：{use}", use=tr(copy.best_for)))
    if copy.workflow_note:
        lines.append(copy.workflow_note)
    if copy.limitations:
        lines.append(copy.limitations)
    if not model.runtime_available:
        lines.append("本软件当前适配尚未完成，暂不能用于识别。")
    return "\n".join(translate(line, current_language()) for line in lines)


def _technical_profile(model: WorkshopModel) -> dict[str, str]:
    if _get_eval_profile is not None:
        try:
            profile = _get_eval_profile(model.key, current_language())
            if isinstance(profile, dict) and profile:
                return profile
        except Exception:
            pass
    if current_language() == "en":
        return _TECHNICAL_PROFILES_EN.get(model.key, _TECHNICAL_PROFILES.get(model.key, {}))
    return _TECHNICAL_PROFILES.get(model.key, {})


def _official_rtf_note(model: WorkshopModel, language: str) -> str:
    """官方 RTF 仅作参考（硬件/协议各异），绝不参与速度评分。"""
    profile = _technical_profile(model)
    for item in profile.get("benchmarks", []):
        if not isinstance(item, dict):
            continue
        metric = str(item.get("metric") or "").lower()
        if "rtf" in metric and "rtfx" not in metric:
            hardware = str(item.get("hardware") or "官方未声明")
            return (
                f"{translate('官方参考 RTF', language)} {item.get('value')}（{hardware}）"
                f"· {translate('不同硬件不互比', language)}"
            )
    return ""


def _reference_evidence(
    model: WorkshopModel,
    entry: dict,
    kind: str,
    caption: str,
    scene_name: str,
    language: str,
    suffix: str = "",
) -> dict[str, object]:
    """第三层：2ByteASR 参考指数（公开基准换算 / 跨表校准 / 综合估算）。"""
    from twobyteasr.local_models.model_benchmarks import REFERENCE_INDEX_VERSION

    score = int(entry["score"])
    approx = bool(entry.get("approx"))
    # 2026-11-12 (user): no 约 on any score; the tooltip still names the basis.
    value = str(score)
    note = f"{translate(entry['label'], language)} · {translate(entry['reason'], language)}"
    if suffix:
        note = f"{suffix} · {note}"
    tooltip = "\n".join((
        f"{translate(caption, language)}：{value}/100",
        translate("2ByteASR 参考指数：1–100 相对选型参考，不是识别正确率。", language),
        (translate("估算分（约）：依据间接证据的档位/校准推导，不是官方同台成绩。", language)
         if approx else translate("换算分：来自公开评测表的相对换算。", language)),
        f"{translate('比较场景', language)}: {scene_name}",
        f"{translate('依据类型', language)}: {translate(entry['label'], language)}",
        f"{translate('推导', language)}: {translate(entry['reason'], language)}",
        translate(entry["detail"], language),
        f"{translate('来源', language)}: {' ; '.join(entry['sources'])}",
        f"{translate('参考版本', language)}: {REFERENCE_INDEX_VERSION} · "
        + translate("核实 2026-09-18", language),
    ))
    if suffix:
        tooltip = suffix + "\n" + tooltip
    return {
        "available": True,
        "value": value,
        "note": note,
        "score": score,
        "approx": approx,
        "tooltip": tooltip,
        "caption": caption,
        "group_id": "reference",
        "basis": entry["basis"],
    }


def _api_model_suffix(model: WorkshopModel, api_model: str | None) -> str:
    """API 卡当前配置型号与预设默认不一致时的透明标注。"""
    if not model.api_preset:
        return ""
    from ..app.ui import ASR_API_PRESETS

    preset = ASR_API_PRESETS.get(model.api_preset) or {}
    default_id = str(preset.get("model") or "")
    current = str(api_model or "").strip()
    channel_defaults = {str((ASR_API_PRESETS.get(key) or {}).get("model") or "").lower()
                        for key in api_presets_of(model)}
    if not current or not default_id or current.lower() in channel_defaults:
        return ""
    if current.lower() in _BENCHMARK_API_ALIASES:
        return (
            f"{translate('已按当前型号', current_language())} {current}"
            + translate("（托管路由未验证）", current_language())
        )
    return (
        f"{translate('当前型号', current_language())} {current} "
        + translate("未单独收录，按预设默认", current_language())
        + f" {default_id} "
        + translate("给参考", current_language())
    )


def _metric_evidence(
    model: WorkshopModel,
    kind: str,
    role: str | None = None,
    scene: str = _DEFAULT_BENCHMARK_SCENE,
    api_model: str | None = None,
) -> dict[str, object]:
    """2ByteASR 参考指数（第三层，卡片默认）+ 严格同组（第二层，兜底/技术说明）。

    第三层综合直接评测、可解释归一化（跨表校准经共同参照 turbo 锚）与间接证据
    档位，覆盖面优先；估算分带"约"与依据，永不伪装官方成绩。分数绑定
    REFERENCE_INDEX_VERSION 的固定参照目录，搜索/筛选/安装态不影响。
    对齐类模型（ALIGNMENT）的 accuracy 走对齐场景（AAS），不与 CER/WER 混算。
    """
    if model.key in {'qwen_aligner','qwen_ultra_aligner','qwen_ultra_head'}:
        return dict(available=False,value='',note='',score=None,tooltip='',caption='',group_id='')
    language = current_language()
    scene_key = model_metric_scene(model, str(scene or _DEFAULT_BENCHMARK_SCENE))
    task = task_for(model.asr_capabilities, model.model_type)
    caption = task.primary_metric if kind == "accuracy" else "速度指数"
    if kind == "accuracy" and task.standalone_asr and scene_key == "en":
        caption = "英语转写准确度"
    scene_name = _benchmark_scene_label(scene_key, language)

    # 自定义入口：按用户配置的 model id 匹配已知模型。
    if model.key == "custom_asr_api" and api_model:
        api_entry = _benchmark_reference_api_model(api_model, kind, scene_key)
        if api_entry is not None and not api_entry.get("unsupported"):
            suffix = f"{api_entry.get('matched_model', api_model)} {translate('参考', language)}"
            return _reference_evidence(
                model, api_entry, kind, caption, scene_name, language, suffix=suffix
            )

    entry = _benchmark_reference_entry(model.key, kind, scene_key)
    if entry is not None and entry.get("unsupported"):
        return {
            "available": False,
            "unsupported": True,
            "value": "不支持该语言",
            "note": f"{scene_name} · " + translate("不支持该场景语言", language)
            + f"（{translate(entry['reason'], language)}）",
            "score": None,
            "tooltip": "\n".join((
                translate("该模型在当前场景明确不支持，不给参考分。", language),
                translate(entry["reason"], language),
                f"{translate('比较场景', language)}: {scene_name}",
            )),
            "caption": caption,
            "group_id": "",
        }
    if entry is not None:
        suffix = _api_model_suffix(model, api_model) if model.api_preset else ""
        return _reference_evidence(
            model, entry, kind, caption, scene_name, language, suffix=suffix
        )

    # 第二层兜底：严格同组（对齐等有直接组的场景仍优先真实表）。
    result = _benchmark_best_score(model.key, kind, scene_key)
    if result is not None:
        group = result["group"]
        score = result["score"]
        metric = group.metric
        raw = f"{metric} {result['value']:g}{group.unit}"
        evidence_label = _benchmark_source_type_label(group.source_type, language)
        note = f"{scene_name} · {evidence_label} · {raw}"
        tooltip = "\n".join((
            f"{translate(caption, language)}：{score}/100",
            translate("同组相对指数：100 = 该基准组相对最佳，不是识别正确率百分比。", language),
            f"{translate('比较场景', language)}: {scene_name}",
            f"{translate('基准组', language)}: {translate(group.label, language)}",
            f"{translate('原始指标', language)}: {raw}（{translate('越低越好', language) if group.direction == 'lower' else translate('越高越好', language)}）",
            f"{translate('评测口径', language)}: {translate(group.protocol, language)}",
            f"{translate('来源', language)}: {translate(group.source_name, language)}",
            f"URL: {group.source_url}",
            f"{translate('核实日期', language)}: {group.verified} · {translate('公式', language)}: {result['formula']}",
        ))
        return {
            "available": True,
            "value": str(score),
            "note": note,
            "score": score,
            "tooltip": tooltip,
            "caption": caption,
            "group_id": group.group_id,
        }
    # 真缺失：写明具体缺口，不编分（不造 0/50/100）。
    gap = translate(_benchmark_reference_gap(model.key, kind), language)
    if kind == "speed":
        rtf_note = _official_rtf_note(model, language)
        parts = [gap or translate("暂无公开速度数据 · 待本机实测", language)]
        if rtf_note:
            parts.append(rtf_note)
        note = " · ".join(parts)
        value = translate("暂无速度数据", language)
    else:
        secondary = _benchmark_secondary_record(model.key, kind, scene_key)
        note = gap or (scene_name + " · " + translate("暂无同组可比数据", language))
        if secondary is not None:
            note += (
                " · " + translate("另有同表数据", language)
                + f" {secondary.metric} {secondary.entries[model.key]:g}{secondary.unit}"
                + f"（{translate(secondary.label, language)}，{translate('见技术说明', language)}）"
            )
        value = translate("暂无可比数据", language)
    return {
        "available": False,
        "value": value,
        "note": note,
        "score": None,
        "tooltip": "\n".join((
            gap or translate("暂无同组可比数据：没有可与该模型直接比较的同协议公开评测。", language),
            translate("不把缺失数据换算成分数；可切换“排序与筛选”中的比较场景。", language),
            f"{translate('比较场景', language)}: {scene_name}",
        )),
        "caption": caption,
        "group_id": "",
    }


def _rating_word(value: int) -> str:
    table = _RATING_WORDS_EN if current_language() == "en" else _RATING_WORDS
    return translate(table.get(value, table[3]), current_language())


def model_is_online(model: WorkshopModel) -> bool:
    return bool(model.api_preset)


def _size_friendly_score(model: WorkshopModel) -> int:
    """Five-step 体积友好 tier derived from the advertised model size."""
    match = re.search(r"(\d+(?:\.\d+)?)", model.size)
    if match is None:
        return 5  # 不占本地空间 / 取决于服务商 → 视为最友好
    gb = float(match.group(1))
    if gb <= 1.0:
        return 5
    if gb <= 1.8:
        return 4
    if gb <= 2.4:
        return 3
    if gb <= 4.4:
        return 2
    return 1


def _install_size_label(size: str) -> str:
    text = str(size or "").strip()
    if not text or text.startswith("安装"):
        return text
    if text.startswith("约") or "GB" in text.upper():
        return f"安装{text}"
    return text


_SCORE_TRACK_HEIGHT = 7
_SCORE_TRACK_MIN_WIDTH = 54


def _active_accent_text() -> str:
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key()).accent_text


def _score_palette() -> tuple[str, str, str, str]:
    """(track, low, mid, high) for the active theme (2026-10-14).

    The warm cream track and fills were fixed literals and drew a bright
    beige stripe on every dark theme; now track and fills come from tokens.
    """
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import blend_hex, theme_definition
    theme = theme_definition(theme_key())
    track = blend_hex(theme.surface, theme.border_strong, 0.45 if theme.is_light else 0.55)
    soften = 0.12 if theme.is_light else 0.18
    return (track, blend_hex(theme.danger, theme.surface, soften), blend_hex(theme.warning, theme.surface, soften),
            blend_hex(theme.success, theme.surface, soften))


def _score_color(score: int) -> QColor:
    score = max(10, min(100, int(score)))
    _track, low, mid, high = (QColor(value) for value in _score_palette())
    left, right, ratio = (
        (low, mid, (score - 10) / 40.0)
        if score <= 50
        else (mid, high, (score - 50) / 50.0)
    )
    return QColor(
        round(left.red() + (right.red() - left.red()) * ratio),
        round(left.green() + (right.green() - left.green()) * ratio),
        round(left.blue() + (right.blue() - left.blue()) * ratio),
    )


class _EvidenceTrack(QWidget):
    """Relative track when comparable; otherwise a deliberately neutral line."""

    def __init__(self, score: int | None, parent=None):
        super().__init__(parent)
        self._score = score
        self.setFixedHeight(16)
        self.setMinimumWidth(_SCORE_TRACK_MIN_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_score(self, score: int | None):
        self._score = score
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track_h = _SCORE_TRACK_HEIGHT
        radius = track_h / 2.0
        track = QRectF(
            0.0, (self.height() - track_h) / 2.0, max(1.0, float(self.width())), track_h
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_score_palette()[0]))
        painter.drawRoundedRect(track, radius, radius)
        if self._score is not None:
            marker = QRectF(track)
            marker.setWidth(
                max(radius * 2, track.width() * max(10, min(100, self._score)) / 100.0)
            )
            painter.setBrush(_score_color(self._score))
            painter.drawRoundedRect(marker, radius, radius)


class RatingBar(QWidget):
    """Official evidence row with a neutral, non-ranking horizontal track."""

    def __init__(self, label: str, evidence: dict, parent=None, *, label_width: int = 42, stacked: bool = False,
                 card: bool = False):
        super().__init__(parent)
        self._label = label
        self._evidence = dict(evidence)
        # stacked (model list, 2026-11-11): a large number centred over a
        # full-width bar; the column header names the metric and the
        # evidence note moves into the tooltip.
        self._stacked = bool(stacked)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5 if stacked else 3)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(7)
        self._caption = QLabel(label)
        self._caption.setObjectName("workshopRatingLabel")
        self._caption.setMinimumWidth(label_width)
        row.addWidget(self._caption)
        self._word = QLabel(str(evidence.get("value") or "—"))
        self._word.setObjectName("workshopRatingWord")
        self._word.setMinimumWidth(0)
        self._word.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._word.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._word, 1)
        box.addLayout(row)
        self._track = _EvidenceTrack(evidence.get("score"))
        box.addWidget(self._track)
        self._note = ElideLabel(str(evidence.get("note") or ""))
        self._note.setObjectName("workshopMetricEvidence")
        box.addWidget(self._note)
        if card:
            # Detail panel metric card: caption, big number, bar, two-line note.
            row.removeWidget(self._caption)
            row.removeWidget(self._word)
            box.insertWidget(0, self._caption)
            box.insertWidget(1, self._word)
            self._caption.setObjectName("workshopMetricCaption")
            self._word.setObjectName("workshopMetricBig")
            self._word.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._track.setFixedHeight(10)
            box.removeWidget(self._note)
            self._note.hide()
            self._card_note = ElideLabel("")
            self._card_note.setObjectName("workshopMetricEvidence")
            box.addWidget(self._card_note)
        if stacked:
            self._caption.hide()
            self._note.hide()
            self._word.setObjectName("workshopRatingNumber")
            self._word.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._track.setFixedHeight(10)
            box.addStretch(1)
        self.setMinimumHeight(40 if stacked else 50)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.set_evidence(evidence)

    def set_evidence(self, evidence: dict):
        self._evidence = dict(evidence)
        value = str(evidence.get("value") or "—")
        note = str(evidence.get("note") or "")
        self._track.set_score(evidence.get("score"))
        self._track.setVisible(bool(evidence.get("available")) and evidence.get("score") is not None)
        caption = str(evidence.get("caption") or self._label)
        self._current_caption = caption
        self._caption.setText(translate(caption, current_language()))
        self._word.setText(value)
        self._word.setToolTip(note if self._stacked and note else value)
        if self._stacked:
            numeric = value.lstrip("约≈~ ").isdigit()
            if self._word.property("numeric") is not numeric:
                self._word.setProperty("numeric", numeric)
                self._word.style().unpolish(self._word)
                self._word.style().polish(self._word)
        self._note.setText(note)
        if getattr(self, "_card_note", None) is not None:
            self._card_note.setText(note)
        self.setAccessibleName(f"{translate(caption, current_language())}, {value}, {note}")
        bind_text(self, str(evidence.get('tooltip') or translate('仅展示可追溯官方证据；不同数据集、指标和硬件不换算成统一分数。', current_language())) + '\n' + translate(COMPARISON_NOTE, current_language()) + ('\n' + translate(SPEED_NOTE, current_language()) if caption == '速度指数' else ''), property='toolTip')

    def show_word(self, text: str) -> None:
        """A short word in the number's place (e.g. 云端), no bar."""
        self._word.setText(translate(text, current_language()))
        self._word.setProperty("numeric", True)
        self._word.style().unpolish(self._word)
        self._word.style().polish(self._word)
        policy = self._track.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._track.setSizePolicy(policy)
        self._track.hide()

    def apply_compact(self, compact: bool):
        self._caption.setMinimumWidth(42 if compact else 48)
        self._track.setMinimumWidth(54 if compact else _SCORE_TRACK_MIN_WIDTH)


class ElideLabel(QLabel):
    """Single-line label that elides to … instead of wrapping or stretching."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._full_text = text
        self.setWordWrap(False)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._apply_elide()

    def setText(self, text: str):
        self._full_text = str(text)
        self._apply_elide()

    def _apply_elide(self):
        metrics = self.fontMetrics()
        elided = metrics.elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, max(12, self.width())
        )
        super().setText(elided)
        self.setToolTip(self._full_text if elided != self._full_text else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()

    def showEvent(self, event):
        # 切换分组时卡片先以窄几何隐藏、再显示；陈旧的省略号必须在
        # 显示时重算（三十二轮：新卡名称在 API tab 首次显示被截断）。
        super().showEvent(event)
        self._apply_elide()


def _icon(name: str, color: str | None = None) -> QIcon:
    return qta.icon(name, color=color or WORKSHOP_TOKENS["ink"])


def _model_logo(model: WorkshopModel, size: QSize) -> QIcon:
    """Compatibility entry point for the application icon warmup."""
    return model_icon(model)


def _load_lock(root: Path) -> dict:
    try:
        return json.loads((root / "dependencies.lock.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"models": {}}


_READINESS_STATUS: dict[str, tuple[tuple[int, int], str]] = {}


def _readiness_status(download_key: str) -> str:
    """Status of a model's readiness receipt, re-read only when it changes."""
    from ..runtime_paths import user_data_root

    receipt = user_data_root() / 'model-readiness' / (str(download_key) + '.json')
    try:
        stat = receipt.stat()
    except OSError:
        return ''
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _READINESS_STATUS.get(str(receipt))
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        readiness = json.loads(receipt.read_text('utf8'))
    except (OSError, ValueError):
        readiness = {}
    status = str(readiness.get('status') or '') if isinstance(readiness, dict) else ''
    _READINESS_STATUS[str(receipt)] = (stamp, status)
    return status


def _registry_fingerprint(registry) -> tuple:
    """What a refresh shows from a registry scan (health and location)."""
    if registry is None:
        return ()
    return (str(registry.error), tuple(sorted(getattr(registry,'pending_keys',()))), json.dumps(getattr(registry,'alignment_readiness',{}),sort_keys=True,ensure_ascii=False), tuple(sorted(
        (key, record.health.value, str(record.installation_path), tuple(record.missing_files))
        for key, record in registry.records.items())))


def installed_model_keys(root: Path) -> set[str]:
    """Return models whose complete required-file set exists locally.

    Source and packaged launches share RuntimePaths.MODEL_ROOT, so a model
    already downloaded beside the git checkout is still INSTALLED when the
    user opens ``2ByteASR.exe``.
    """
    import time as _t
    from .model_registry import scan_model_registry

    _t0 = _t.perf_counter()
    registry = scan_model_registry(install_root=Path(root))
    installed = registry.installed_keys()
    _dt = (_t.perf_counter() - _t0) * 1000
    try:
        if GUI_PROFILE_ENABLED and _dt > 5:
            print(f"[perf] installed_model_keys scan ~{int(_dt)}ms (keys={len(installed)})")
    except Exception:
        pass
    return installed


def cleanup_orphan_download_temps(root: Path, active_download_keys: set[str] | None = None) -> int:
    """Maintain receipted staging only when enabled, idle and past policy TTL."""
    # Receipt/state and OS lock establish ownership. Legacy unknown files are
    # inventoried for manual review, rather than guessed from a .part suffix.
    from ..runtime_paths import get_runtime_paths
    from .model_download_cache import scan_download_transactions, cleanup_download_transaction
    from ..storage.storage_service import StorageService
    policy = StorageService().policy()
    if not policy['enabled']: return 0
    staging = get_runtime_paths().model_root / '.downloads'
    removed = 0
    for transaction in scan_download_transactions(staging):
        result = cleanup_download_transaction(transaction, staging_root=staging,
            active_keys=set(active_download_keys or ()), expired_only=True, resume_days=policy['resume_days'])
        removed += len(result['removed'])
    return removed


def model_install_path(root: Path, download_key: str) -> Path | None:
    from .model_registry import scan_model_registry

    record = scan_model_registry(install_root=Path(root)).record(str(download_key))
    if record is None:
        spec = _load_lock(root).get("models", {}).get(str(download_key))
        if not isinstance(spec, dict):
            return None
        candidate = (root / str(spec.get("path", ""))).resolve()
        return candidate if candidate.is_dir() else None
    return record.installation_path if record.installation_path.is_dir() else None




WORKSHOP_QSS = NAVIGATION_QSS + """
QWidget#modelWorkshopRoot {
    background: #f8f6f0;
    color: #28261f;
}
QFrame#workshopSidebar {
    background: #f2f1ea;
    border: 1px solid #ddd6c8;
    border-radius: 18px;
}
QFrame#workshopContent {
    background: #fbfaf6;
    border: 1px solid #ddd6c8;
    border-radius: 18px;
}
QFrame#workshopDownloadActivity {
    background: #f0f4ec;
    border: 1px solid #b8c9ae;
    border-radius: 8px;
}
QLabel#workshopDownloadActivityText {
    color: #355f3a;
    font-size: 12px;
    font-weight: 600;
}
QProgressBar#workshopDownloadActivityProgress {
    background: #dce5d7;
    border: 0;
    border-radius: 4px;
    min-height: 8px;
    max-height: 8px;
}
QProgressBar#workshopDownloadActivityProgress::chunk {
    background: #577d4d;
    border-radius: 4px;
}
QFrame#workshopDetail {
    background: #faf5ea;
    border: 1px solid #ddd6c8;
    border-radius: 18px;
}
QLabel#workshopPageTitle {
    color: #28261f;
    font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", "Microsoft YaHei";
    font-size: 21px;
    font-weight: 700;
}
QLabel#workshopDetailTitle {
    color: #28261f;
    font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", "Microsoft YaHei";
    font-size: 21px;
    font-weight: 700;
}
QLabel#workshopModelTitle {
    color: #28261f;
    font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", "Microsoft YaHei";
    font-size: 16px;
    font-weight: 700;
}
QLabel#workshopMuted { color: #625f57; font-size: 12px; font-weight: 500; }
QLabel#workshopTiny { color: #6f6b61; font-size: 11px; }
QLabel#workshopRatingLabel {
    color: #5f5b53;
    font-size: 11px;
    font-weight: 600;
}
QLabel#workshopRatingWord {
    color: #56534c;
    font-size: 11px;
    font-weight: 600;
}
QLabel#workshopMetricEvidence {
    background: transparent;
    color: #8a857a;
    border: 0;
    font-size: 9px;
    font-weight: 500;
}
QLabel#workshopReferenceIndex {
    background: transparent;
    color: #6f6b61;
    border: 0;
    font-size: 10px;
    font-weight: 700;
}
QLabel#workshopSection { color: #28261f; font-size: 13px; font-weight: 700; }
QLabel#workshopGood { color: #577d4d; font-size: 12px; font-weight: 600; }
QLabel#workshopRatingAccuracy {
    background: #f0f4ec;
    color: #577d4d;
    border: 1px solid #d5e0cb;
    border-radius: 8px;
    padding: 3px 7px;
    font-size: 10px;
    font-weight: 600;
}
QLabel#workshopRatingSpeed {
    background: #f7edd9;
    color: #8f6228;
    border: 1px solid #ead9b9;
    border-radius: 8px;
    padding: 3px 7px;
    font-size: 10px;
    font-weight: 600;
}
QLabel#workshopBadge {
    background: #e4ebdd;
    color: #577d4d;
    border-radius: 9px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
}
QFrame#workshopComboCard {
    background: #fffefa;
    border: 1px solid #ddd6c8;
    border-radius: 15px;
}
QLabel#workshopComboHeading {
    color: #28261f;
    font-family: "Source Han Sans SC Medium", "Microsoft YaHei UI";
    font-size: 15px;
    font-weight: 600;
}
QLabel#workshopComboRole {
    color: #6f6b61;
    font-size: 10px;
}
QLabel#workshopComboModel {
    color: #28261f;
    font-size: 13px;
    font-weight: 600;
}
QLabel#workshopComboStatus {
    color: #8a857a;
    font-size: 10px;
    font-weight: 600;
}
QLabel#workshopComboStatus[ready="true"] { color: #577d4d; }
QFrame#workshopRule { background: #ddd6c8; border: 0; }
QPushButton#workshopNav {
    background: transparent;
    color: #6f6b61;
    border: 0;
    border-radius: 10px;
    text-align: left;
    padding: 8px 10px;
    min-height: 20px;
    font-weight: 600;
}
QPushButton#workshopNav:hover { background: #ebe9e1; color: #28261f; }
QPushButton#workshopNav:checked {
    background: #e4ebdd;
    color: #577d4d;
    font-weight: 600;
}
QPushButton#workshopTab {
    background: #fffefa;
    color: #28261f;
    border: 1px solid #ddd6c8;
    border-radius: 10px;
    padding: 6px 12px;
    min-height: 18px;
    font-weight: 600;
}
QPushButton#workshopTab:hover { border-color: #d4b783; background: #fffaf2; }
QPushButton#workshopTab:checked {
    background: #577d4d;
    color: white;
    border-color: #577d4d;
}
QLineEdit#workshopSearch {
    background: #fffefa;
    color: #28261f;
    border: 1px solid #ddd6c8;
    border-radius: 11px;
    padding: 7px 10px;
    min-height: 24px;
}
QLineEdit#workshopSearch:focus { border: 1.5px solid #577d4d; }
QScrollArea#workshopScroll, QScrollArea#workshopScroll QWidget#qt_scrollarea_viewport {
    background: #fbfaf6;
    border: 0;
}
QWidget#workshopScrollHost {
    background: #fbfaf6;
    border: 0;
}
QFrame#workshopModelCard {
    background: #fffefa;
    border: 1px solid #ded2c0;
    border-radius: 12px;
}
QFrame#workshopModelCard[selected="true"] {
    background: #f0f4ec;
    border: 2px solid #64875b;
}
QFrame#workshopModelCard:hover {
    background: #fffdf8;
    border-color: #c7ad80;
}
QFrame#workshopModelCard[selected="true"]:hover {
    background: #eef3e8;
    border: 2px solid #577d4d;
}
QWidget#workshopCardInfo,
QWidget#workshopCardMetrics,
QWidget#workshopCardActions {
    background: transparent;
    border: 0;
}
QLabel#workshopMonogram {
    background: transparent;
    color: #6f6b61;
    border: 0;
    font-family: "Georgia", "Times New Roman";
    font-size: 12px;
    font-weight: 700;
}
QPushButton#workshopAction, QPushButton#workshopSecondary {
    background: #fffefa;
    color: #28261f;
    border: 1px solid #ddd6c8;
    border-radius: 10px;
    padding: 7px 12px;
    min-height: 18px;
    font-weight: 700;
}
QPushButton#workshopAction:hover, QPushButton#workshopSecondary:hover {
    background: #fffaf2;
    border-color: #d4b783;
}
QPushButton#workshopAction:pressed, QPushButton#workshopSecondary:pressed { padding-top: 9px; padding-bottom: 7px; }
QPushButton#workshopAction:disabled { color: #9a968d; background: #f1eee7; }
QPushButton#workshopCardUninstall {
    background: transparent;
    color: #8a5a4c;
    border: 0;
    padding: 3px 7px;
    min-height: 16px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#workshopCardUninstall:hover { color: #6f4035; text-decoration: underline; }

QLabel#langPill {
    background: #f4efe5;
    color: #665f52;
    border: 1px solid #e5dac8;
    border-radius: 8px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 500;
}

QLabel#workshopRecommendationBadge {
    background: #eaf1e5;
    color: #3f6b3c;
    border: 1px solid #b9ccb2;
    border-radius: 8px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 700;
}

QLabel#recTag {
    background: #eaf0e3;
    color: #3f6b2f;
    border: 1px solid #b7c8a8;
    border-radius: 9px;
    padding: 0 6px;
    font-size: 11px;
    font-weight: 700;
}

QComboBox#workshopSourceCombo {
    padding: 6px 12px;
    min-height: 28px;
    min-width: 180px;
    font-weight: 600;
}
QComboBox#workshopSourceCombo::drop-down { border: 0; width: 22px; }
QDialog#modelDownloadDialog { background: transparent; }
QFrame#modelDownloadCard {
    background: #fbfaf6;
    border: 1px solid #d9cfbf;
    border-radius: 14px;
}
QFrame#modelDownloadTitleBar {
    background: #fbfaf6;
    border: 0;
    border-bottom: 1px solid #e8e0d4;
}
QLabel#modelDownloadChromeTitle {
    color: #353128;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#modelDownloadChromeClose {
    background: transparent;
    border: 0;
    border-radius: 7px;
    min-width: 30px;
    min-height: 28px;
    max-width: 30px;
    max-height: 28px;
}
QPushButton#modelDownloadChromeClose:hover { background: #f5e5df; }
QPushButton#workshopPrimary {
    background: #577d4d;
    color: white;
    border: 1px solid #577d4d;
    border-radius: 11px;
    padding: 10px 14px;
    min-height: 20px;
    font-weight: 700;
}
QPushButton#workshopPrimary:hover { background: #4b7043; border-color: #4b7043; }
QPushButton#workshopPrimary:pressed { padding-top: 12px; padding-bottom: 10px; }
QProgressBar#workshopCapability {
    background: #e4ded2;
    border: 0;
    border-radius: 4px;
    min-height: 8px;
    max-height: 8px;
}
QProgressBar#workshopCapability::chunk { background: #577d4d; border-radius: 4px; }
QLabel#workshopKindBadge {
    background: #efe8da;
    color: #5b564c;
    border: 1px solid #e2d7c5;
    border-radius: 8px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#workshopSizeBadge {
    background: #f6ecda;
    color: #745f3c;
    border: 1px solid #e8d5b6;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#workshopStateBadge {
    background: #efebe3;
    color: #666158;
    border: 1px solid #e1d9cc;
    border-radius: 8px;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: 600;
}
QLabel#workshopStateBadge[tone="ready"] {
    background: #e6efe2;
    color: #4f7c4d;
    border-color: #ccddc7;
}
QLabel#workshopStateBadge[tone="missing"] {
    background: #f8eddc;
    color: #94672f;
    border-color: #ead5b5;
}
QLabel#workshopInstallSizeCard {
    background: #f0e9da;
    color: #6f6248;
    border: 1px solid #e2d7c0;
    border-radius: 12px;
    padding: 10px 12px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#workshopRecommendationReason {
    background: transparent;
    color: #53644d;
    border: 0;
    font-size: 12px;
    font-weight: 500;
}
QFrame#workshopHealthCard {
    background: #fffefa;
    border: 1px solid #ddd6c8;
    border-radius: 16px;
}
QWidget#workshopSortPopover {
    background: #fffefa;
    border: 1px solid #ddd6c8;
    border-radius: 12px;
}
QPlainTextEdit#workshopDownloadLog {
    background: #fffefa;
    color: #3f3c35;
    border: 1px solid #ddd6c8;
    border-radius: 12px;
    padding: 10px;
    font-family: "Cascadia Mono", "Source Han Sans SC Medium";
    font-size: 11px;
}
QDialog#technicalDetails {
    background: #fffefa;
    border: 0;
}
QFrame#technicalDetailsPanel {
    background: #fffefa;
    border: 0;
    border-radius: 0;
}
QLabel#technicalDetailsTitle {
    background: transparent;
    color: #28261f;
    font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", "Microsoft YaHei";
    font-size: 21px;
    font-weight: 700;
}
QLabel#technicalDetailsSummary {
    background: transparent;
    color: #625f57;
    font-size: 13px;
    font-weight: 500;
}
QLabel#technicalDetailsHeading {
    background: transparent;
    color: #28261f;
    font-family: "Source Han Sans SC", "思源黑体", "Microsoft YaHei UI", "Microsoft YaHei";
    font-size: 13px;
    font-weight: 700;
}
QLabel#technicalDetailsBody {
    background: transparent;
    color: #4e4b44;
    font-size: 12px;
    font-weight: 500;
}
QLabel#technicalFactLabel {
    background: transparent;
    color: #777066;
    font-size: 11px;
    font-weight: 600;
}
QLabel#technicalFactValue {
    background: transparent;
    color: #403d37;
    font-size: 12px;
    font-weight: 500;
}
QLabel#technicalLink {
    background: transparent;
    color: #4b7043;
    font-size: 11px;
    font-weight: 600;
}
QFrame#techInfoCard {
    background: #f7f3eb;
    border: 1px solid #e4dbcc;
    border-radius: 10px;
}
QLabel#techInfoLabel {
    background: transparent;
    color: #777066;
    border: 0;
    font-size: 10px;
    font-weight: 500;
}
QLabel#techInfoValue {
    background: transparent;
    color: #302e29;
    border: 0;
    font-size: 12px;
    font-weight: 600;
}
QLabel#technicalCapability {
    background: #f4efe5;
    color: #5f6457;
    border: 1px solid #e1d8c9;
    border-radius: 8px;
    padding: 2px 7px;
    font-size: 10px;
    font-weight: 600;
}
QFrame#technicalBenchmark {
    background: transparent;
    border: 1px solid #e4dbcc;
    border-radius: 8px;
}
QWidget#technicalBenchmarkHeader {
    background: #f3eee5;
    border: 0;
}
QLabel#technicalBenchmarkHeaderText {
    background: transparent;
    color: #6d675d;
    border: 0;
    font-size: 10px;
    font-weight: 600;
}
QLabel#technicalBenchmarkCell {
    background: transparent;
    color: #403d37;
    border: 0;
    font-size: 11px;
    font-weight: 500;
}
QFrame#technicalEvaluation {
    background: #f1f5ee;
    border: 1px solid #dce6d7;
    border-radius: 10px;
}
QFrame#technicalEvaluation QLabel#technicalDetailsHeading,
QFrame#technicalEvaluation QLabel#technicalDetailsBody {
    background: transparent;
}
QWidget#technicalSection {
    background: transparent;
    border: 0;
}
QScrollArea#technicalDetailsScroll, QScrollArea#technicalDetailsScroll QWidget#qt_scrollarea_viewport,
QWidget#technicalDetailsScrollHost { background: transparent; border: 0; }
"""

# The QSS stays readable as ordinary Qt CSS while the actual palette comes
# from the shared application tokens above.
for _source, _token in (
    ("#f8f6f0", "page"),
    ("#f2f1ea", "sidebar"),
    ("#fbfaf6", "content"),
    ("#fffefa", "surface"),
    ("#faf5ea", "detail"),
    ("#f6f0e4", "detail"),
    ("#ddd6c8", "border"),
    ("#d4b783", "border_warm"),
    ("#577d4d", "green"),
    ("#4b7043", "green_hover"),
    ("#e4ebdd", "green_soft"),
    ("#f0f4ec", "green_subtle"),
    ("#28261f", "ink"),
    ("#6f6b61", "muted"),
):
    WORKSHOP_QSS = WORKSHOP_QSS.replace(_source, WORKSHOP_TOKENS[_token])


def _workshop_theme_override(theme) -> str:
    """Pin Workshop-owned surfaces and text to the semantic theme contract."""
    from ..design.typography import TITLE_FONT_STACK, UI_FONT_STACK
    from ..design.tokens import WEIGHT_SCALE
    return f"""
QLabel#workshopPageTitle, QLabel#workshopDetailTitle, QLabel#technicalDetailsTitle {{
    font-family: {TITLE_FONT_STACK}; font-weight: {WEIGHT_SCALE['heavy']};
}}
QLabel#workshopModelTitle, QLabel#technicalDetailsHeading {{
    font-family: {UI_FONT_STACK}; font-weight: {WEIGHT_SCALE['semibold']};
}}
QWidget#modelWorkshopRoot {{ background: {theme.app_background}; color: {theme.text}; }}
QLabel#workshopLanguageNote {{
    background: {theme.warning_soft}; color: {theme.text}; border: 1px solid {theme.border};
    border-radius: 10px; padding: 8px 12px; font-size: 13px;
}}
QFrame#workshopSidebar {{
    background: {theme.surface_muted}; color: {theme.text};
    border-color: {theme.border};
}}
QFrame#workshopContent,
QScrollArea#workshopScroll,
QScrollArea#workshopScroll QWidget#qt_scrollarea_viewport,
QWidget#workshopScrollHost {{
    background: {theme.surface}; color: {theme.text}; border-color: {theme.border};
}}
QFrame#workshopDetail {{
    background: {theme.surface_elevated}; color: {theme.text};
    border-color: {theme.border};
}}
QFrame#workshopDownloadActivity {{
    background: {theme.accent_soft}; border-color: {theme.border};
}}
QLabel#workshopDownloadActivityText,
QLabel#workshopGood,
QLabel#workshopRecommendationReason,
QLabel#technicalLink {{ color: {theme.success}; }}
QProgressBar#workshopDownloadActivityProgress,
QProgressBar#workshopCapability {{ background: {theme.surface_muted}; }}
QProgressBar#workshopDownloadActivityProgress::chunk,
QProgressBar#workshopCapability::chunk {{ background: {theme.success}; }}
QLabel#workshopPageTitle,
QLabel#workshopDetailTitle,
QLabel#workshopModelTitle,
QLabel#workshopSection,
QLabel#workshopComboHeading,
QLabel#workshopComboModel,
QLabel#technicalDetailsTitle,
QLabel#technicalDetailsHeading,
QLabel#technicalFactValue,
QLabel#techInfoValue,
QLabel#technicalBenchmarkCell {{ color: {theme.text}; }}
QLabel#workshopMuted,
QLabel#workshopRatingLabel,
QLabel#workshopRatingWord,
QLabel#workshopComboRole,
QLabel#technicalDetailsSummary,
QLabel#technicalDetailsBody {{ color: {theme.text_secondary}; }}
QLabel#workshopTiny,
QLabel#workshopMetricEvidence,
QLabel#workshopReferenceIndex,
QLabel#workshopComboStatus,
QLabel#workshopMonogram,
QLabel#technicalFactLabel,
QLabel#techInfoLabel,
QLabel#technicalBenchmarkHeaderText {{ color: {theme.text_muted}; }}
QFrame#workshopComboCard,
QFrame#workshopModelCard,
QFrame#workshopHealthCard,
QWidget#workshopSortPopover,
QFrame#modelDownloadCard,
QFrame#modelDownloadTitleBar,
QDialog#technicalDetails,
QFrame#technicalDetailsPanel {{
    background: {theme.surface_elevated}; color: {theme.text};
    border-color: {theme.border};
}}
QFrame#workshopModelCard[selected="true"] {{
    background: {theme.selected}; border-color: {theme.accent};
}}
QFrame#workshopModelCard:hover {{
    background: {theme.control_hover}; border-color: {theme.border_strong};
}}
QFrame#workshopModelCard[selected="true"]:hover {{
    background: {theme.selected}; border-color: {theme.accent_hover};
}}
QPushButton#workshopNav {{ color: {theme.text_secondary}; }}
QPushButton#workshopNav:hover {{ background: {theme.control_hover}; color: {theme.text}; }}
QPushButton#workshopNav:checked {{ background: {theme.accent_tint}; color: {theme.text}; }}
QPushButton#workshopTab,
QPushButton#workshopAction,
QPushButton#workshopSecondary {{
    background: {theme.control_background}; color: {theme.text}; border-color: {theme.border};
}}
QPushButton#workshopTab:hover,
QPushButton#workshopAction:hover,
QPushButton#workshopSecondary:hover {{
    background: {theme.control_hover}; border-color: {theme.border_strong};
}}
QPushButton#workshopTab:checked {{
    background: {theme.accent_tint}; color: {theme.text}; border-color: {theme.accent};
}}
QPushButton#workshopPrimary {{
    background: {theme.accent}; color: {theme.text_on_accent}; border-color: {theme.accent};
}}
QPushButton#workshopPrimary:hover {{ background: {theme.accent_hover}; border-color: {theme.accent_hover}; }}
QPushButton#workshopAction:disabled {{ background: {theme.surface_muted}; color: {theme.disabled}; }}
QLineEdit#workshopSearch,
QComboBox#workshopSourceCombo,
QPlainTextEdit#workshopDownloadLog {{
    background: {theme.surface_input}; color: {theme.text}; border-color: {theme.border};
    selection-background-color: {theme.selected}; selection-color: {theme.text};
}}
QLineEdit#workshopSearch:focus,
QComboBox#workshopSourceCombo:hover {{ border-color: {theme.accent}; }}
QFrame#workshopRule {{ background: {theme.border}; }}
QLabel#workshopBadge,
QLabel#workshopRecommendationBadge,
QLabel#recTag,
QLabel#workshopStateBadge[tone="ready"],
QFrame#technicalEvaluation {{
    background: {theme.accent_soft}; color: {theme.success}; border-color: {theme.border};
}}
QLabel#workshopRatingAccuracy {{
    background: {theme.accent_soft}; color: {theme.success}; border-color: {theme.border};
}}
QLabel#workshopRatingSpeed,
QLabel#workshopStateBadge[tone="missing"] {{
    background: {theme.warning_soft}; color: {theme.warning}; border-color: {theme.border};
}}
QLabel#workshopKindBadge,
QLabel#workshopSizeBadge,
QLabel#workshopStateBadge,
QLabel#langPill,
QLabel#technicalCapability {{
    background: {theme.surface_muted}; color: {theme.text_secondary}; border-color: {theme.border};
}}
QLabel#workshopInstallSizeCard,
QFrame#techInfoCard,
QWidget#technicalBenchmarkHeader {{
    background: {theme.surface_muted}; color: {theme.text}; border-color: {theme.border};
}}
QFrame#technicalBenchmark {{ border-color: {theme.border}; }}
QLabel#modelDownloadChromeTitle {{ color: {theme.text}; }}
QPushButton#modelDownloadChromeClose:hover {{ background: {theme.danger_soft}; }}
QPushButton#workshopToolButton {{
    background: {theme.timeline}; color: {theme.text}; border: 0; border-radius: 10px;
    padding: 8px 13px; font-weight: 600;
}}
QPushButton#workshopToolButton:hover {{ background: {theme.selected}; }}
QPushButton#workshopToolButton:pressed {{ background: {theme.accent_tint}; }}
QLabel#workshopColumnCaption {{ color: {theme.text_muted}; font-size: 12px; font-weight: 700; padding: 2px 0; }}
QLabel#workshopRatingNumber {{ color: {theme.text_muted}; font-size: 12px; font-weight: 600; }}
QLabel#workshopRatingNumber[numeric="true"] {{ color: {theme.text}; font-size: 21px; font-weight: 700; }}
QWidget#workshopCardText {{ background: transparent; }}
"""


@emphasized
def build_workshop_qss(theme=None) -> str:
    """Build Workshop QSS from the active application theme."""
    from ..design.qss_retheme import retheme_qss
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition

    active = theme or theme_definition(theme_key())
    from ..design.control_qss import build_control_qss
    from ..design.surface_qss import build_surface_qss
    return (retheme_qss(WORKSHOP_QSS, active) + _workshop_theme_override(active) + build_control_qss(active)
            + build_surface_qss(active) + _workshop_design_a_qss(active))


def _workshop_design_a_qss(t) -> str:
    """2026-11-11 workshop design A; last so it wins over the shared sheets."""
    from ..design.typography import TITLE_FONT_STACK
    from ..design.ui_theme import blend_hex
    on_accent = getattr(t, "text_on_accent", "") or "#ffffff"
    heavy = f"font-family: {TITLE_FONT_STACK}; font-weight: 800;"
    tint = blend_hex(t.surface, t.text, 0.085 if t.is_light else 0.14)
    tint_hover = blend_hex(t.surface, t.text, 0.14 if t.is_light else 0.2)
    count_bg = blend_hex(t.surface, t.text, 0.12 if t.is_light else 0.2)
    row_hover = blend_hex(t.surface, t.text, 0.035 if t.is_light else 0.06)
    return f"""
QPushButton#workshopToolButton {{ background: {tint}; color: {t.text}; border: 0; border-radius: 10px;
    padding: 8px 11px; {heavy} font-size: 13px; }}
QPushButton#workshopToolButton:hover {{ background: {tint_hover}; }}
QFrame#workshopDetail QPushButton#workshopToolButton {{ background: {t.surface_elevated}; border: 1px solid {t.border_strong}; }}
QFrame#workshopDetail QPushButton#workshopToolButton:hover {{ background: {tint}; }}
QPushButton#workshopAction {{ {heavy} }}
QLabel#workshopColumnCaption {{ {heavy} font-size: 12px; color: {t.text_muted}; }}
QFrame#workshopModelCard {{ background: transparent; border: 0; border-bottom: 1px solid {t.border}; border-radius: 0; }}
QFrame#workshopModelCard:hover {{ background: {row_hover}; border: 0; border-bottom: 1px solid {t.border}; border-radius: 0; }}
QFrame#workshopModelCard[selected="true"],
QFrame#workshopModelCard[selected="true"]:hover {{ background: {t.selected}; border: 0;
    border-bottom: 1px solid transparent; border-radius: 12px; }}
QLabel#workshopModelTitle {{ color: {t.text}; font-size: 19px; {heavy} }}
QFrame#workshopModelCard QLabel#workshopMuted {{ font-size: 14px; }}
QLabel#workshopCaution {{ font-size: 13px; font-weight: 600; color: {t.danger}; background: {t.danger_soft};
    border: 1.5px solid {t.danger}; border-radius: 10px; padding: 6px 10px; }}
QFrame#workshopTabBar {{ background: transparent; border: 0; border-bottom: 1px solid {t.border}; }}
QPushButton#workshopTab {{ background: transparent; border: 0; border-bottom: 3px solid transparent; border-radius: 0;
    color: {t.text_secondary}; font-size: 15px; {heavy} padding: 8px 40px 8px 2px; min-height: 22px; }}
QPushButton#workshopTab:hover {{ color: {t.text}; background: transparent; }}
QPushButton#workshopTab:checked {{ color: {t.accent}; border-bottom: 3px solid transparent; background: transparent; }}
QLabel#workshopTabCount {{ background: {count_bg}; color: {t.text}; border-radius: 10px; padding: 1px 8px;
    min-width: 16px; min-height: 18px; max-height: 18px; qproperty-alignment: AlignCenter;
    font-size: 12px; {heavy} }}
QLabel#workshopRatingNumber[numeric="true"] {{ font-size: 23px; {heavy} }}
RatingBar[metricKind="accuracy"] QLabel#workshopRatingNumber[numeric="true"],
RatingBar[metricKind="accuracy"] QLabel#workshopMetricBig {{ color: {t.success}; }}
RatingBar[metricKind="speed"] QLabel#workshopRatingNumber[numeric="true"],
RatingBar[metricKind="speed"] QLabel#workshopMetricBig {{ color: {t.warning}; }}
QLabel#workshopFactKey {{ color: {t.text_muted}; font-size: 12px; }}
QLabel#workshopFlowChip {{ background: {t.surface_elevated}; color: {t.text}; border: 1px solid {t.border}; border-radius: 6px;
    padding: 2px 5px; font-size: 12px; {heavy} }}
QLabel#workshopFlowChipLast {{ background: {t.warning_soft}; color: {t.warning}; border-radius: 6px; padding: 2px 5px;
    font-size: 12px; {heavy} }}
QLabel#workshopFlowArrow {{ color: {t.text_muted}; {heavy} padding: 2px 0; }}
QLabel#workshopRecommendationBadge {{ background: {t.info_soft}; color: {t.info}; border: 0; border-radius: 6px;
    padding: 2px 7px; font-size: 11px; font-weight: 700; }}
QLabel#workshopSizeText {{ background: transparent; border: 0; color: {t.text_secondary}; font-size: 12px;
    font-weight: 600; padding: 2px 2px; }}
QLabel#workshopStateBadge, QLabel#workshopKindBadge {{ border-radius: 6px; padding: 3px 9px; font-size: 12px; font-weight: 600; }}
QFrame#workshopComboCard {{ background: {t.timeline}; border: 0; border-radius: 14px; }}
QLabel#workshopComboHeading {{ color: {t.text}; font-size: 15px; }}
QLabel#workshopComboRole {{ color: {t.text_muted}; font-size: 11px; font-weight: 600; }}
QLabel#workshopComboModel {{ color: {t.text}; font-size: 13px; font-weight: 600; }}
QLabel#workshopComboStatus {{ background: {t.warning_soft}; color: {t.warning}; border-radius: 6px; padding: 1px 7px;
    font-size: 11px; font-weight: 600; }}
QLabel#workshopComboStatus[ready="true"] {{ background: {t.success_soft}; color: {t.success}; }}
QFrame#workshopHealthCard {{ background: transparent; border: 0; }}
QProgressBar#workshopHealthBar {{ background: {t.border}; border: 0; border-radius: 3px; }}
QProgressBar#workshopHealthBar::chunk {{ background: {t.text_secondary}; border-radius: 3px; }}
QFrame#workshopDetail {{ background: {t.panel}; border: 0; border-left: 1px solid {t.border}; border-radius: 0; }}
QLabel#workshopDetailTitle {{ color: {t.text}; font-size: 20px; {heavy} }}
QLabel#workshopDetailCaption {{ color: {t.text_secondary}; font-size: 13px; {heavy} }}
QLabel#workshopDetailBody {{ color: {t.text}; font-size: 13px; }}
QFrame#workshopMetricCard, QFrame#workshopFactCard {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
QLabel#workshopMetricCaption {{ color: {t.text_secondary}; font-size: 13px; {heavy} }}
QLabel#workshopMetricBig {{ color: {t.text}; font-size: 36px; {heavy} }}
QLabel#workshopFactStrong {{ color: {t.text}; {heavy} font-size: 13px; }}
QPushButton#workshopDangerText {{ background: {t.surface_elevated}; color: {t.danger}; border: 1px solid {t.border_strong};
    border-radius: 10px; padding: 8px 10px; {heavy} }}
QPushButton#workshopDangerText:hover {{ background: {t.danger_soft}; }}
QPushButton#workshopDangerText:disabled {{ color: {t.disabled}; }}
QPushButton#workshopPrimary, QFrame#workshopDetail QPushButton[buttonRole="primary"] {{ background: {t.accent};
    color: {on_accent}; border: 1px solid {t.accent}; border-radius: 12px; font-size: 15px; {heavy} min-height: 40px; }}
QLabel#workshopComboHeading, QLabel#workshopComboModel {{ {heavy} }}
QLabel#workshopStateBadge, QLabel#workshopKindBadge, QLabel#workshopRecommendationBadge {{ {heavy} }}
"""


class _PillFlowLayout(QLayout):
    """Pills left to right, wrapping to a new line when the row is full."""

    def __init__(self, parent=None, spacing: int = 5):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 2, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        margins = self.contentsMargins()
        return self._arrange(QRect(0, 0, width, 0), False) + margins.top() + margins.bottom()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        margins = self.contentsMargins()
        self._arrange(rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom()), True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _arrange(self, rect, apply):
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line:
                x, y, line = rect.x(), y + line + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.spacing()
            line = max(line, hint.height())
        return y + line - rect.y()


def _workshop_languages(wide: bool):
    """(languages, columns) of the list's language grid: ten in 5 x 2 when wide, else six in 3 x 2."""
    from .model_languages import BADGE_LANGUAGES, WORKSHOP_LANGUAGES
    return (WORKSHOP_LANGUAGES, WORKSHOP_LANGUAGE_GRID_COLUMNS) if wide else (BADGE_LANGUAGES, 3)


def _workshop_wide_languages(logical_width: float) -> bool:
    """Whether a list row this wide (logical px) has room for the ten-language grid."""
    return logical_width >= WORKSHOP_WIDE_LANGUAGES_MIN


def _workshop_language_width(wide: bool = True) -> int:
    """One logical width shared by every row, including translated labels."""
    from PySide6.QtGui import QFont,QFontMetrics
    from ..design.typography import TITLE_FONT_STACK
    from .model_language_badges import grid_label
    font=QFont();font.setFamilies([name.strip(' \"\'') for name in TITLE_FONT_STACK.split(',')])
    font.setPixelSize(13);weighted_font(font, QFont.Weight.ExtraBold)
    metrics=QFontMetrics(font)
    language=current_language()
    languages,columns=_workshop_languages(wide)
    cell=max(metrics.horizontalAdvance(grid_label(code,language,languages)) for code in languages)+20
    floor=WORKSHOP_LANGUAGE_COLUMN if wide else WORKSHOP_LANGUAGE_COLUMN_NARROW
    return max(floor,cell*columns+5*(columns-1))


def model_list_header() -> QWidget:
    """Column captions over model rows (workshop design A, 2026-11-11)."""
    header = _ListHeader()
    header.setObjectName("workshopListHeader")
    row = QHBoxLayout(header)
    from ..app.ui_zoom import set_layout,set_size
    # The same inner margin as each row, plus its one-pixel frame.
    set_layout(row,margins=(12,2,12,0),spacing=WORKSHOP_COLUMN_SPACING)

    def caption(text, width=None, align=Qt.AlignmentFlag.AlignLeft, tip=""):
        label = QLabel()
        bind_text(label, text)
        if tip:
            bind_text(label, tip, property="toolTip")
        label.setObjectName("workshopColumnCaption")
        label.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        if width:
            set_size(label,fixed_w=width)
        return label

    row.addWidget(caption("模型"), 1)
    languages=caption("支持语言", _workshop_language_width(header.wide_languages), Qt.AlignmentFlag.AlignHCenter)
    row.addWidget(languages)
    def sync_header(factor):
        from ..app.ui_zoom import px
        if header.width() > 0 and factor:
            header.wide_languages = _workshop_wide_languages(header.width() / factor)
        set_size(languages,fixed_w=_workshop_language_width(header.wide_languages))
        margin=px(12,header)+1
        top=px(2,header)
        row.setContentsMargins(margin,top,margin,0)
        row.setProperty('_uiZoomLayoutLast',[margin,top,margin,0,row.spacing()])
    header.apply_ui_zoom=sync_header
    from ..app.ui_zoom import effective_factor
    sync_header(effective_factor(header))
    metrics = QHBoxLayout()
    set_layout(metrics,margins=(0,0,0,0),spacing=WORKSHOP_METRIC_SPACING)
    metrics.addWidget(caption("准确度", WORKSHOP_METRIC_COLUMN, Qt.AlignmentFlag.AlignHCenter, COMPARISON_NOTE))
    metrics.addWidget(caption("速度", WORKSHOP_METRIC_COLUMN, Qt.AlignmentFlag.AlignHCenter, SPEED_NOTE))
    row.addLayout(metrics)
    row.addWidget(caption("操作", WORKSHOP_ACTION_COLUMN, Qt.AlignmentFlag.AlignHCenter))
    return header


class _ListHeader(QWidget):
    """The caption row; its language caption follows the rows' wide/narrow grid."""

    wide_languages = True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        from ..app.ui_zoom import effective_factor, logical
        wide = _workshop_wide_languages(logical(self.width(), self))
        if wide != self.wide_languages:
            self.wide_languages = wide
            sync = getattr(self, "apply_ui_zoom", None)
            if sync is not None:
                sync(effective_factor(self))


class _StatePill(PillLabel):
    """The row's state badge, as wide as the widest usual state (2026-12-21).

    User: entering the workshop, sizes and positions change a moment later. The pills beside it
    (本地 / 在线, the size) moved whenever a check or a download changed this text."""

    USUAL = ("当前使用", "已就绪", "未安装", "检查中")

    def sizeHint(self):
        from ..app.ui_zoom import px
        hint = super().sizeHint()
        metrics, language = self.fontMetrics(), current_language()
        around = max(px(18, self), QLabel.sizeHint(self).width() - metrics.horizontalAdvance(self.text()))
        width = max(metrics.horizontalAdvance(translate(text, language)) for text in self.USUAL) + around
        return QSize(max(hint.width(), width), hint.height())


class ModelCard(QFrame):
    selected = Signal(str)
    action_requested = Signal(str)
    download_requested = Signal(str)
    uninstall_requested = Signal(str)
    api_configure_requested = Signal(str)

    def set_action_state(self, text, enabled):
        bind_text(self.action, text)
        if self.action.isEnabled()!=bool(enabled):self.action.setEnabled(bool(enabled))

    def __init__(self, model: WorkshopModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.setObjectName("workshopModelCard")
        self.setProperty("selected", False)
        self.setProperty("recommended", bool(getattr(model, "recommended", False)))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(84)
        self._compact = None
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(14, 10, 14, 10)
        self._root.setSpacing(8)
        self._row = QHBoxLayout()
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(WORKSHOP_COLUMN_SPACING)
        self._root.addLayout(self._row, 1)

        self.monogram = QLabel()
        self.monogram.setObjectName("workshopMonogram")
        self.monogram.setProperty("selected", False)
        self.monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.monogram.setFixedSize(WORKSHOP_MONOGRAM, WORKSHOP_MONOGRAM)
        self.monogram.setToolTip(model.name)
        self._paint_monogram()
        self._row.addWidget(self.monogram, 0, Qt.AlignmentFlag.AlignVCenter)

        self.info_host = QWidget(self)
        self.info_host.setObjectName("workshopCardInfo")
        # 2026-11-11 (workshop design A): one table row per model. The info
        # block holds three columns that line up with the list header:
        # name + full description + facts | 支持语言 | 准确度 · 速度.
        columns = QHBoxLayout(self.info_host)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(WORKSHOP_COLUMN_SPACING)
        text_host = self._text_host = QWidget(self.info_host)
        text_host.setObjectName("workshopCardText")
        text_host.setMinimumWidth(0)
        text_host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        text = QVBoxLayout(text_host)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        # Names and descriptions are shown in full (wrapping), never elided;
        # the recommendation badge follows the name on the same line.
        self.title_label = QLabel(model.name)
        self.title_label.setWordWrap(True)
        self.title_label.setMinimumWidth(0)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        # A wrapping label in a row is offered its minimum width first: ask
        # for the whole name (up to a sane cap) so it wraps only when narrow.
        self._title_full_width = self.title_label.fontMetrics().horizontalAdvance(model.name) + 6
        bind_text(self.title_label, model.name)
        bind_text(self.title_label, model.name, property='toolTip')
        self.title_label.setObjectName("workshopModelTitle")
        self.title_label.setProperty('uiZoomOwnSize',True)
        title_row.addWidget(self.title_label, 0)
        self.recommendation_badge = None
        if getattr(model, "recommended", False):
            self.recommendation_badge = PillLabel(
                "★ 推荐", "workshopRecommendationBadge"
            )
            bind_text(self.recommendation_badge, "2ByteASR 推荐", property="toolTip")
            title_row.addWidget(
                self.recommendation_badge, 0, Qt.AlignmentFlag.AlignVCenter
            )
        title_row.addStretch(1)
        text.addLayout(title_row)
        self.summary_label = QLabel(model_scene(model))
        self.summary_label.setWordWrap(True)
        self.summary_label.setMinimumWidth(0)
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary_label.setObjectName("workshopMuted")
        text.addWidget(self.summary_label)
        if model.key in RECORDING_SERVICES and RECORDING_SERVICES[model.key].caution:
            self.caution_label = bind_text(QLabel(), RECORDING_SERVICES[model.key].caution)
            self.caution_label.setObjectName("workshopCaution")
            self.caution_label.setWordWrap(True)
            self.caution_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            text.addWidget(self.caution_label)
        facts_host = QWidget(text_host)
        facts_host.setObjectName("workshopCardFacts")
        # Wraps instead of squeezing the pills in a narrow window.
        facts = _PillFlowLayout(facts_host, spacing=5)
        self.state_badge = _StatePill("", "workshopStateBadge")
        self.state_badge.setProperty("tone", "muted")
        facts.addWidget(self.state_badge)
        self.kind_badge = PillLabel(
            "在线" if model_is_online(model) else "本地",
            "workshopKindBadge",
        )
        facts.addWidget(self.kind_badge)
        size_text = ui_literal(_install_size_label(model.size), current_language())
        self.size_label = PillLabel(size_text, "workshopSizeText")
        bind_text(self.size_label, '体积 {size_text}', property='accessibleName', size_text=size_text)
        self.size_label.setToolTip(SIZE_NOTE)
        facts.addWidget(self.size_label)
        # Task tags (语音转写 · 说话人 …) live in the detail panel, not the row.
        self.language_pills = []
        text.addWidget(facts_host)
        columns.addWidget(text_host, 1, Qt.AlignmentFlag.AlignVCenter)

        # 2026-10-18: the same six language badges on every row, in the same
        # place, so one column (e.g. 日语) can be scanned down the list.
        from .model_language_badges import LanguageBadgeRow
        from .model_languages import WORKSHOP_LANGUAGES, language_support
        self._wide_languages = True
        columns_count = WORKSHOP_LANGUAGE_GRID_COLUMNS
        self.language_row = LanguageBadgeRow(grid_columns=columns_count, show_more=False,
                                             languages=WORKSHOP_LANGUAGES)
        self.language_row.set_support(language_support(model.key, WORKSHOP_LANGUAGES))
        self.language_row.setFixedWidth(WORKSHOP_LANGUAGE_COLUMN)
        grid=self.language_row.layout()
        grid.setColumnStretch(columns_count,0)
        for column in range(columns_count):grid.setColumnStretch(column,1)
        for badge in self.language_row.badges.values():
            badge.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        columns.addWidget(self.language_row, 0, Qt.AlignmentFlag.AlignVCenter)

        self.metrics_host = QWidget(self.info_host)
        self.metrics_host.setObjectName("workshopCardMetrics")
        self.metrics_host.setProperty('uiZoomOwnSize',True)
        self.metrics_host.setFixedWidth(WORKSHOP_METRIC_COLUMN * 2 + WORKSHOP_METRIC_SPACING)
        policy = self.metrics_host.sizePolicy()
        # A model without evidence keeps its (empty) columns so rows stay aligned.
        policy.setRetainSizeWhenHidden(True)
        self.metrics_host.setSizePolicy(policy)
        metrics = QVBoxLayout(self.metrics_host)
        metrics.setContentsMargins(0, 0, 0, 0)
        metrics.setSpacing(0)
        self.reference_index_label = QLabel("2ByteASR 参考指数")
        self.reference_index_label.setObjectName("workshopReferenceIndex")
        self.reference_index_label.setToolTip(COMPARISON_NOTE)
        self.reference_index_label.hide()
        metrics.addWidget(self.reference_index_label)
        metric_row = QHBoxLayout()
        metric_row.setContentsMargins(0, 0, 0, 0)
        metric_row.setSpacing(WORKSHOP_METRIC_SPACING)
        self.accuracy_bar = RatingBar(
            "转写准确度", _metric_evidence(model, "accuracy"), label_width=72, stacked=True
        )
        self.speed_bar = RatingBar(
            "速度指数", _metric_evidence(model, "speed"), label_width=64, stacked=True
        )
        metric_row.addWidget(self.accuracy_bar, 1)
        metric_row.addWidget(self.speed_bar, 1)
        metrics.addLayout(metric_row)
        columns.addWidget(self.metrics_host, 0, Qt.AlignmentFlag.AlignVCenter)
        self._row.addWidget(self.info_host, 1)

        self.action_host = QWidget(self)
        self.action_host.setObjectName("workshopCardActions")
        self.action_host.setFixedWidth(WORKSHOP_ACTION_COLUMN)
        action_box = QVBoxLayout(self.action_host)
        action_box.setContentsMargins(0, 0, 0, 0)
        action_box.setSpacing(5)
        self.action_controls = QWidget(self.action_host)
        action_controls = QVBoxLayout(self.action_controls)
        action_controls.setContentsMargins(0, 0, 0, 0)
        action_controls.setSpacing(5)
        action_controls.addStretch(1)
        self.action = QPushButton(self.action_controls)
        self.action.setObjectName("workshopAction")
        self.action.setMinimumWidth(82)
        # The column has one width. Left to the language pass, the button kept the width of the text
        # it had at its last showing and stood 9 px off for one frame after a tab change (2026-12-21).
        self.action.setProperty("flexibleWidth", True)
        self.action.clicked.connect(lambda: self.action_requested.emit(model.key))
        action_controls.addWidget(self.action)
        self.download = bind_text(QPushButton(self.action_controls), "下载")
        self.download.setObjectName("workshopAction")
        self.download.clicked.connect(lambda: self.download_requested.emit(model.key))
        self.download.setVisible(bool(model.variants))
        action_controls.addWidget(self.download)
        self.uninstall = QPushButton("卸载", self.action_controls)
        self.uninstall.setObjectName("workshopCardUninstall")
        bind_text(self.uninstall, '永久删除已确认归属的模型文件；再次使用需要下载', property='toolTip')
        self.uninstall.clicked.connect(lambda: self.uninstall_requested.emit(model.key))
        self._uninstall_unknown = False
        self.uninstall.hide()
        action_controls.addWidget(self.uninstall)
        # 三十四轮：API 卡加显式「配置」入口——配置完成后用户没有任何办法
        # 再次打开 key/模型/地址编辑窗（"使用"已不再弹窗）。
        self.configure = QPushButton("配置", self.action_controls)
        self.configure.setObjectName("workshopCardUninstall")
        bind_text(self.configure, '打开该服务的模型、地址与 API Key 配置窗口', property='toolTip')
        self.configure.setCursor(Qt.CursorShape.PointingHandCursor)
        self.configure.clicked.connect(
            lambda: self.api_configure_requested.emit(model.api_preset or "")
        )
        if not model.api_preset:
            self.configure.hide()
        action_controls.addWidget(self.configure)
        action_controls.addStretch(1)
        action_box.addWidget(self.action_controls, 1)
        self._row.addWidget(self.action_host, 0)
        # Unavailable evidence never acquires a synthetic score.
        self.accuracy_bar.setProperty("metricKind", "accuracy")
        self.speed_bar.setProperty("metricKind", "speed")
        self._show_cloud_speed()
        self.metrics_host.setVisible(model_is_online(model) or any(
            bool(_metric_evidence(model, kind).get("available"))
            for kind in ("accuracy", "speed")
        ))
        self.info_host.setMinimumWidth(0)
        self.info_host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._sync_column_sizes()

    def _sync_column_sizes(self):
        from ..app.ui_zoom import set_layout,set_size,px
        set_size(self,min_h=84)
        set_size(self.monogram,fixed_w=WORKSHOP_MONOGRAM,fixed_h=WORKSHOP_MONOGRAM)
        set_size(self.language_row,fixed_w=_workshop_language_width(self._wide_languages))
        self.metrics_host.setFixedWidth(px(WORKSHOP_METRIC_COLUMN,self)*2+px(WORKSHOP_METRIC_SPACING,self))
        set_size(self.action_host,fixed_w=WORKSHOP_ACTION_COLUMN)
        set_layout(self._root,margins=(12,8,12,8),spacing=6)
        set_layout(self._row,margins=(0,0,0,0),spacing=WORKSHOP_COLUMN_SPACING)
        set_layout(self.info_host.layout(),margins=(0,0,0,0),spacing=WORKSHOP_COLUMN_SPACING)
        if os.environ.get('TWOBYTEASR_WORKSHOP_COLUMNS_ONLY') == '1':
            from ..app.ui_zoom import effective_factor
            self._column_sync_sample = dict(factor=effective_factor(self),language=self.language_row.width(),metrics=self.metrics_host.width(),action=self.action_host.width())

    def apply_ui_zoom(self,factor):
        self._set_wide_languages(_workshop_wide_languages(self.width()/factor))
        self._sync_column_sizes()
        self._apply_compact_layout(self.width()/factor<760)
        if getattr(self,'_logo_factor',None)!=factor:
            self._logo_factor=factor;self._paint_monogram()

    def _queue_owner_columns(self):
        parent = self.parentWidget()
        while parent is not None:
            if isinstance(parent, ModelWorkshopPage):
                parent._queue_column_sync()
                break
            parent = parent.parentWidget()

    def showEvent(self, event):
        super().showEvent(event)
        self._queue_owner_columns()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, 'language_row') and event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            self._queue_owner_columns()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() == event.oldSize().width():
            return  # vertical compression in a filter pass cannot change column widths
        self._compact_title_pending = True
        if not self.isVisible():
            # A hidden workshop is laid out by any grab() elsewhere; the card
            # catches up when it shows (2026-11-19, opening a project).
            self._resize_pending = True
            return
        self._resize_pending = False
        self._apply_resize()

    def showEvent(self, event):
        if getattr(self, '_resize_pending', False):
            self._resize_pending = False
            self._apply_resize()
        super().showEvent(event)

    def _apply_resize(self):
        available_width = self.width()
        ancestor = self.parentWidget()
        while ancestor is not None:
            if isinstance(ancestor,QScrollArea):
                available_width = min(available_width, ancestor.viewport().width())
                break
            ancestor = ancestor.parentWidget()
        from ..app.ui_zoom import logical
        self._set_wide_languages(_workshop_wide_languages(logical(self.width(),self)))
        self._apply_compact_layout(logical(available_width,self) < 760)
        self._sync_column_sizes()

    def _set_wide_languages(self, wide: bool):
        if wide == self._wide_languages:
            return
        self._wide_languages = wide
        languages, columns = _workshop_languages(wide)
        self.language_row.set_grid_languages(languages, columns)
        self._sync_column_sizes()

    def _apply_compact_layout(self, compact: bool):
        cap = 240 if compact else 380
        from ..app.ui_zoom import px
        # Measured with the polished (bold) font, which the sheet applies late.
        full = self.title_label.fontMetrics().horizontalAdvance(self.model.name) + px(8,self)
        fixed=24+WORKSHOP_MONOGRAM+WORKSHOP_COLUMN_SPACING*4+_workshop_language_width(self._wide_languages)+WORKSHOP_METRIC_COLUMN*2+WORKSHOP_METRIC_SPACING+WORKSHOP_ACTION_COLUMN
        badge=self.recommendation_badge.sizeHint().width()+px(8,self) if self.recommendation_badge is not None else 0
        width = min(full,px(cap,self),max(px(70,self),self.width()-px(fixed,self)-badge))
        if self.title_label.minimumWidth() != width:
            self.title_label.setMinimumWidth(width)
        if self._compact is compact:
            return
        self._compact = compact
        self._sync_column_sizes()
        from ..app.ui_zoom import set_size
        set_size(self.action,min_w=82)
        self.accuracy_bar.apply_compact(compact)
        self.speed_bar.apply_compact(compact)
        self.updateGeometry()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.model.key)
        super().mousePressEvent(event)

    def set_selected(self, selected: bool):
        selected = bool(selected)
        if getattr(self, "_selected_state", None) is selected:
            return
        self._selected_state = selected
        self.setProperty("selected", selected)
        self.monogram.setProperty("selected", selected)
        for widget in (self, self.monogram):
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def sync_configure_button(self, state: str) -> None:
        """An unconfigured API card's main button already says 配置: no second one."""
        visible = bool(self.model.api_preset) and state != "configure"
        if self.configure.isHidden() == visible:
            self.configure.setVisible(visible)

    def _keep_uninstall_room(self, keep: bool) -> None:
        policy = self.uninstall.sizePolicy()
        if policy.retainSizeWhenHidden() != keep:
            policy.setRetainSizeWhenHidden(keep)
            self.uninstall.setSizePolicy(policy)

    def release_uninstall_room(self) -> None:
        """Before the page is seen: a row without 「卸载」 has its main button in the middle again."""
        self._keep_uninstall_room(self._uninstall_unknown)

    def set_uninstall_available(self, visible: bool, enabled: bool = True, unknown: bool = False):
        """``unknown``: the model files are still being read. 「卸载」 has its place then, and as long
        as the row is in sight, so the main button does not move when the answer comes (2026-12-21)."""
        visible = bool(visible)
        enabled = bool(enabled)
        self._uninstall_unknown = bool(unknown)
        if unknown or not self.isVisible():
            self._keep_uninstall_room(self._uninstall_unknown)
        elif not self.uninstall.isHidden():
            self._keep_uninstall_room(True)
        if self.uninstall.isHidden() == visible:
            self.uninstall.setVisible(visible)
        if self.uninstall.isEnabled() != enabled:
            self.uninstall.setEnabled(enabled)

    def _paint_monogram(self):
        self.monogram.setPixmap(model_tile_pixmap(
            self.model, self.monogram.width(), self.devicePixelRatioF()))

    def refresh_theme_palette(self):
        self._paint_monogram()
        parent = self.parentWidget()
        while parent is not None:
            if isinstance(parent, ModelWorkshopPage):
                parent._queue_column_sync()
                break
            parent = parent.parentWidget()

    def set_state_badge(self, text: str, tone: str = "muted"):
        label = str(text or "").strip()
        normalized_tone = tone if tone in {"ready", "missing", "muted"} else "muted"
        state = (label, normalized_tone)
        if getattr(self, "_state_badge_state", None) == state:
            return
        self._state_badge_state = state
        self.state_badge.setProperty("tone", normalized_tone)
        bind_text(self.state_badge,label)
        self.state_badge.setVisible(bool(label))
        self.state_badge.style().unpolish(self.state_badge)
        self.state_badge.style().polish(self.state_badge)

    def set_reference_role(
        self, role: str, scene: str | None = None, api_model: str | None = None
    ):
        # Scores are keyed by scenario and model. Changing the browser role
        # updates the action, but has no effect on either evidence table.
        signature = (scene, api_model, current_language())
        if getattr(self, "_reference_signature", None) == signature:
            return  # every filter / refresh pass re-applies the same values
        self._reference_signature = signature
        scope = model_metric_scene(self.model, scene or _DEFAULT_BENCHMARK_SCENE)
        bind_text(self.reference_index_label, '2ByteASR 参考指数 · {value0}', value0=_benchmark_scene_label(scope, current_language()))
        self.accuracy_bar.set_evidence(
            _metric_evidence(self.model, "accuracy", role, scene, api_model)
        )
        self.speed_bar.set_evidence(
            _metric_evidence(self.model, "speed", role, scene, api_model)
        )
        self._show_cloud_speed()

    def _show_cloud_speed(self) -> None:
        """An online model without a speed figure runs in the cloud: say so."""
        if model_is_online(self.model) and not self.speed_bar._evidence.get("available"):
            self.speed_bar.show_word("云端")










class _DownloadTitleBar(QFrame):
    def __init__(self, dialog: "ModelDownloadDialog", title: str):
        super().__init__(dialog)
        self.dialog = dialog
        self._drag_offset: QPoint | None = None
        self.setObjectName("modelDownloadTitleBar")
        self.setFixedHeight(42)
        row = QHBoxLayout(self)
        row.setContentsMargins(15, 5, 8, 5)
        self.title = QLabel(title)
        self.title.setObjectName("modelDownloadChromeTitle")
        row.addWidget(self.title)
        row.addStretch(1)
        close = QPushButton()
        close.setObjectName("modelDownloadChromeClose")
        close.setIcon(qta.icon("fa5s.times", color="#9b5c4f"))
        close.setIconSize(QSize(14, 14))
        bind_text(close, '关闭', property='toolTip')
        bind_text(close, '关闭下载窗口', property='accessibleName')
        close.clicked.connect(dialog._hide_without_stopping)
        row.addWidget(close)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.dialog.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_offset = (
                event.globalPosition().toPoint() - self.dialog.frameGeometry().topLeft()
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.dialog.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)


# Display names for download sources when an event carries only the internal mode.
_SOURCE_NAMES = {'MODELSCOPE': 'ModelScope', 'HF_OFFICIAL': 'Hugging Face 官方', 'HF_MIRROR': 'HF 镜像（可能回源官方）'}

# Plain-language reason shown when AUTO moves on to the next download source.
_SOURCE_FAILURE_REASONS = {
    'network_timeout': '连接超时', 'dns': '域名无法解析', 'connection': '连接中断', 'proxy': '代理无法连接',
    'tls_certificate': '证书验证失败', 'http_access': '拒绝访问', 'source_unavailable': '没有该文件',
    'rate_limited': '暂时限流', 'checksum': '文件校验未通过', 'invalid_response': '返回内容不正确',
    'revision_incompatible': '版本与锁定不同', 'disk_space': '磁盘空间不足', 'permission': '没有写入权限',
}

# Progress of the PyTorch wheels fetched by scripts/install_managed_backend.py.
_RUNTIME_DOWNLOAD_MARKER = '[2BYTEASR_RUNTIME_DOWNLOAD] '


def _size_text(value: int) -> str:
    return f'{value / 2**30:.2f} GiB' if value >= 2**30 else f'{value / 2**20:.1f} MiB'


class ModelDownloadDialog(QDialog):
    diagnostic_finished = Signal(object)
    completed = Signal(bool, str)

    def refresh_theme_palette(self) -> None:
        from .download_widgets import download_dialog_qss
        self.setStyleSheet(emphasis_qss(build_workshop_qss() + download_dialog_qss()))
        for widget in (getattr(self, 'step_track', None), getattr(self, 'activity_graph', None)):
            if widget is not None:
                widget.update()  # painted from the theme tokens

    def __init__(
        self,
        root: Path,
        model: WorkshopModel,
        parent=None,
        *,
        download_keys: tuple[str, ...] | list[str] | None = None,
        display_name: str | None = None,
        operation: str = "prepare",
    ):
        super().__init__(parent)
        self.root = root
        self.model = model
        self.operation = operation
        self._operation_timeout = False
        requested = download_keys or ([model.download_key] if model.download_key else [])
        self.download_keys = tuple(dict.fromkeys(str(key) for key in requested if key))
        self.display_name = display_name or model.name
        language = current_language()
        self._output_buffer = ""
        self._paused = False
        self._finished_ok = False
        self._result_sound_played = False
        self._phase = 'preparing'
        self._journal = None
        self._stage_started = 0.0
        self.process = _HiddenProcessBridge(self) if os.name == "nt" or sys.platform == 'darwin' else QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._finished_v2)
        (bind_text(self, f'Download {self.display_name} - 2ByteASR', property='windowTitle') if language == 'en' else bind_text(self, '下载 {value0} - 2ByteASR', property='windowTitle', value0=self.display_name))
        self.setObjectName("modelDownloadDialog")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(False)
        # Do not auto-delete while a download may be running in background.
        # We allow closing the window without stopping the task.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        # 2026-10-21 redesign: step track, current-task card with measured figures,
        # activity graph and a notice that says where it is stuck and what to do.
        self.resize(800, 680)
        self.setMinimumSize(420, 280)
        from ..app.window_constraints import install_window_bounds
        install_window_bounds(self, within_parent=True)
        from .download_activity import DownloadActivity, ProcessTreeProbe
        from .download_widgets import ActivityGraph, StepTrack, WrapRow, download_dialog_qss
        self.setStyleSheet(emphasis_qss(build_workshop_qss() + download_dialog_qss()))
        self._activity = DownloadActivity({item.download_key: item.name for item in MODELS if item.download_key})
        self._probe = ProcessTreeProbe()
        self._failure_text = ''
        self._resume_with_source = ''
        self._notice_actions: tuple = ()
        self._notice_level = ''

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("modelDownloadCard")
        shell.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 0, 22, 16)
        layout.setSpacing(10)
        self.title_bar = _DownloadTitleBar(self, self.windowTitle())
        layout.addWidget(self.title_bar)
        header = QHBoxLayout()
        header.setSpacing(12)
        title = QLabel(
            f"Preparing {self.display_name}"
            if language == "en"
            else ui_literal("正在准备 {name}", language).format(name=self.display_name)
        )
        title.setObjectName("workshopDetailTitle")
        title.setWordWrap(True)
        self.headline = title
        header.addWidget(title, 1)
        self.health_pill = QLabel(tr('未开始'))
        self.health_pill.setObjectName('downloadHealthPill')
        self.health_pill.setProperty('tone', 'muted')
        header.addWidget(self.health_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)
        note = QLabel("窗口会一直保留；可断点续传，不需要重新安装 2ByteASR。")
        if sys.platform == 'darwin' and set(self.download_keys) <= MLX_DOWNLOAD_KEYS:
            note.setText('Apple Silicon 本地模型（MLX）：首次准备会联网下载私有运行库（不含 PyTorch）与模型，'
                         '完成后用自带的英文样本实际跑一次推理。社区 MLX 实现，兔白尚未在真机完成验收。')
        elif sys.platform == 'darwin' and set(self.download_keys) <= MAC_GPU_INSTALL_KEYS:
            note.setText('Apple 芯片 GPU（MPS）：首次准备会联网下载 PyTorch 运行库与模型，完成后在这台 Mac 上用自带样本实际跑一次，'
                         '通过才启用。MOSS 与 FireRed 用的是共享内存，建议 16 GB 以上；内存较小时请先关闭其他程序。')
        elif sys.platform == 'darwin':
            from ..system.platform_macos import macos_copy
            note.setText(macos_copy(
                '当前使用 SenseVoice CPU：模型 MPS 适配尚未验证。首次准备自动联网；取消后已校验资源保持。',
                'SenseVoice uses CPU: model support for MPS is not verified. Initial preparation connects automatically; verified resources remain after cancellation.',
                'SenseVoice は CPU を使用します。モデルの MPS 対応は未検証です。初回は自動で接続し、中止後も検証済みリソースは保持します。'))
        note.setWordWrap(True)
        note.setObjectName("downloadSubtitle")
        self.note_label = note
        self._note_text = note.text()
        layout.addWidget(note)

        body = QWidget()
        body.setObjectName('downloadBody')
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 4, 0, 4)
        body_layout.setSpacing(12)
        self.step_track = StepTrack()
        self.step_track.set_rows(self._activity.step_rows(0.0), 'accent')
        body_layout.addWidget(self.step_track)

        # Where it is stuck and what to do comes first: at the user's 175% DPI with
        # 120% interface zoom the body scrolls, and a notice below the task card
        # was out of sight (2026-10-22).
        self.notice = QFrame()
        self.notice.setObjectName('downloadNotice')
        self.notice.setProperty('tone', 'warn')
        notice_layout = QVBoxLayout(self.notice)
        notice_layout.setContentsMargins(16, 12, 16, 12)
        notice_layout.setSpacing(6)
        self.notice_title = QLabel()
        self.notice_title.setObjectName('downloadNoticeTitle')
        self.notice_title.setWordWrap(True)
        notice_layout.addWidget(self.notice_title)
        self.notice_where = QLabel()
        self.notice_where.setObjectName('downloadNoticeWhere')
        self.notice_where.setWordWrap(True)
        notice_layout.addWidget(self.notice_where)
        self.notice_body = QLabel()
        self.notice_body.setObjectName('downloadNoticeBody')
        self.notice_body.setWordWrap(True)
        self.notice_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        notice_layout.addWidget(self.notice_body)
        self.notice_buttons = WrapRow(spacing=8)
        notice_layout.addLayout(self.notice_buttons)
        self.notice.hide()
        body_layout.addWidget(self.notice)

        self.task_card = QFrame()
        self.task_card.setObjectName('downloadTaskCard')
        task_layout = QVBoxLayout(self.task_card)
        task_layout.setContentsMargins(16, 14, 16, 14)
        task_layout.setSpacing(8)
        self.task_title = QLabel()
        self.task_title.setObjectName('downloadTaskTitle')
        self.task_title.setWordWrap(True)
        task_layout.addWidget(self.task_title)
        self.task_bar = QProgressBar()
        self.task_bar.setObjectName('downloadTaskBar')
        self.task_bar.setTextVisible(False)
        self.task_bar.setRange(0, 1000)
        self.task_bar.hide()
        task_layout.addWidget(self.task_bar)
        self.task_figures = QLabel()
        self.task_figures.setObjectName('downloadTaskFigures')
        self.task_figures.setWordWrap(True)
        task_layout.addWidget(self.task_figures)
        self.task_source = QLabel()
        self.task_source.setObjectName('downloadTaskSource')
        self.task_source.setWordWrap(True)
        task_layout.addWidget(self.task_source)
        # The newest line the installer printed (2026-10-21): what it is doing
        # right now, for every step, without opening the raw log.
        self.task_output = ElideLabel('')
        self.task_output.setObjectName('downloadTaskOutput')
        self.task_output.hide()
        task_layout.addWidget(self.task_output)
        # The installer's own wording (before start, results, pause); the card
        # shows it whenever no task is running.
        self.progress_status = QLabel("选择下载源后，点击“开始下载”。")
        self.progress_status.setObjectName("downloadTaskMessage")
        self.progress_status.setWordWrap(True)
        self.progress_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        task_layout.addWidget(self.progress_status)
        live = QHBoxLayout()
        live.setSpacing(12)
        self.activity_graph = ActivityGraph()
        self.activity_graph.setToolTip(tr('最近 90 秒每秒收到或写入的数据量；一条平线表示没有数据在动。'))
        live.addWidget(self.activity_graph, 2)
        live_text = QWidget()
        live_text_layout = QVBoxLayout(live_text)
        live_text_layout.setContentsMargins(0, 0, 0, 0)
        live_text_layout.setSpacing(0)
        # One label per figure: a narrow window wraps between figures, never inside one.
        self.activity_parts = WrapRow(spacing=6)
        self._activity_part_labels = []
        for _index in range(4):
            label = QLabel()
            label.setObjectName('downloadActivityText')
            label.hide()
            self.activity_parts.addWidget(label)
            self._activity_part_labels.append(label)
        live_text_layout.addLayout(self.activity_parts)
        self.activity_status = QLabel('尚未启动')
        self.activity_status.setObjectName('downloadActivityText')
        self.activity_status.setWordWrap(True)
        live_text_layout.addWidget(self.activity_status)
        live.addWidget(live_text, 3)
        task_layout.addLayout(live)
        # Kept for the workshop page's background mirror and older scripts; the
        # card's own bar above only shows measured progress (no busy animation).
        self.progress = QProgressBar()
        self.progress.setObjectName("workshopCapability")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        task_layout.addWidget(self.progress)
        body_layout.addWidget(self.task_card)


        events_header = QHBoxLayout()
        events_label = QLabel('最近动态')
        events_label.setObjectName('downloadSectionLabel')
        events_header.addWidget(events_label)
        events_header.addStretch(1)
        self.log = QPlainTextEdit()
        self.log.setObjectName("workshopDownloadLog")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setMinimumHeight(180)
        self.log_toggle = QPushButton('查看原始日志')
        self.log_toggle.setObjectName('workshopSecondary')
        self.log_toggle.setCheckable(True)
        self.log_toggle.toggled.connect(self.log.setVisible)
        events_header.addWidget(self.log_toggle)
        body_layout.addLayout(events_header)
        self.events_box = QWidget()
        self.events_box.setObjectName('downloadEvents')
        events_grid = QGridLayout(self.events_box)
        events_grid.setContentsMargins(2, 0, 0, 0)
        events_grid.setHorizontalSpacing(8)
        events_grid.setVerticalSpacing(4)
        events_grid.setColumnStretch(2, 1)
        self._event_rows = []
        for row in range(5):
            stamp, dot, text = QLabel(), QLabel('●'), QLabel()
            stamp.setObjectName('downloadEventTime')
            dot.setObjectName('downloadEventDot')
            text.setObjectName('downloadEventText')
            text.setWordWrap(True)
            events_grid.addWidget(stamp, row, 0, Qt.AlignmentFlag.AlignTop)
            events_grid.addWidget(dot, row, 1, Qt.AlignmentFlag.AlignTop)
            events_grid.addWidget(text, row, 2)
            for widget in (stamp, dot, text):
                widget.hide()
            self._event_rows.append((stamp, dot, text))
        self.events_empty = QLabel('开始后，这里会列出每一步的结果、换来源和重试。')
        self.events_empty.setObjectName('downloadEventText')
        events_grid.addWidget(self.events_empty, 5, 0, 1, 3)
        body_layout.addWidget(self.events_box)
        body_layout.addWidget(self.log, 1)
        self.log.hide()
        body_layout.addStretch(0)
        scroll = QScrollArea()
        scroll.setObjectName('downloadBodyScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        scroll.viewport().setAutoFillBackground(False)
        body.setAutoFillBackground(False)
        self.body_scroll = scroll
        layout.addWidget(scroll, 1)

        rule = QFrame()
        rule.setObjectName('downloadFooterRule')
        layout.addWidget(rule)
        # Wraps onto two lines in a narrow window instead of overlapping.
        source_row = WrapRow(spacing=7)
        source_box = QWidget()
        source_box_layout = QHBoxLayout(source_box)
        source_box_layout.setContentsMargins(0, 0, 0, 0)
        source_box_layout.setSpacing(7)
        source_label = QLabel("下载源")
        source_label.setObjectName("workshopTiny")
        source_box_layout.addWidget(source_label)
        source_row.addWidget(source_box)
        self.source_combo = QComboBox()
        self.source_combo.setObjectName("workshopSourceCombo")
        for choice in user_facing_source_choices():
            self.source_combo.addItem(choice["label"], choice["mode"])
        self.source_combo.setCurrentIndex(0)
        # download_models.ps1 / macos_model_prepare map the choice to runtime sources (2026-10-28).
        bind_text(self.source_combo, '下载源也决定运行环境（Python、PyTorch 和依赖包）从哪里下载：选 ModelScope 或 HF 镜像时国内镜像在前，'
                  '选 Hugging Face 官方时官方在前，选自动时先测各来源的速度再排顺序。下载中变慢或停住会换来源接着下。'
                  '所有文件都按锁定的 SHA-256 校验。',
                  property='toolTip')
        source_box_layout.addWidget(self.source_combo)
        self.check_download_button = QPushButton('检查模型下载')
        self.check_download_button.setObjectName('workshopSecondary')
        self.check_download_button.clicked.connect(self._check_download)
        source_row.addWidget(self.check_download_button)
        self.copy_diagnostic_button = QPushButton('复制诊断')
        self.copy_diagnostic_button.setObjectName('workshopSecondary')
        self.copy_diagnostic_button.clicked.connect(self._copy_diagnostic)
        self.copy_diagnostic_button.setEnabled(False)
        source_row.addWidget(self.copy_diagnostic_button)
        self._diagnostic_report = None
        self._diagnostic_cancel = threading.Event()
        self.diagnostic_finished.connect(self._diagnostic_complete)
        self.export_diagnostic_button = QPushButton('导出部署诊断')
        self.export_diagnostic_button.setObjectName('workshopSecondary')
        self.export_diagnostic_button.setProperty('wrapRowEnd', True)
        self.export_diagnostic_button.clicked.connect(self._export_deployment_diagnostic)
        source_row.addWidget(self.export_diagnostic_button)
        layout.addLayout(source_row)
        self._last_log_at = 0.0
        self._activity_timer = QTimer(self)
        self._activity_timer.timeout.connect(self._refresh_activity_clock)
        self._activity_timer.start(1000)
        # Structured runtime state for real progress (P0-5 / P0-6)
        self._current_file = ""
        self._files_seen: list[str] = []
        self._file_total_expected = max(1, len(self.download_keys))
        self._last_bytes = 0
        self._last_time = 0.0
        self._speed = 0.0
        self._started_at = 0.0
        self._total_bytes_hint = 0  # best known total for current file if provided
        self._overall_file_index = 0
        self._overall_file_total = max(1, len(self.download_keys))
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.rebuild_runtime_button = QPushButton('重建专用环境')
        self.rebuild_runtime_button.setObjectName('workshopSecondary')
        self.rebuild_runtime_button.setToolTip('重新准备所选模型的专用 Python 和依赖；保留已校验模型与用户数据。')
        self.rebuild_runtime_button.clicked.connect(self._rebuild_runtime)
        self.rebuild_runtime_button.setVisible(True)
        actions.addWidget(self.rebuild_runtime_button)
        self._repair_requested = False
        actions.addStretch(1)
        self.start_button = QPushButton("开始下载")
        if sys.platform == 'darwin' and self.download_keys == ('sensevoice',):
            self.start_button.setProperty('platformPrepare', 'sensevoice-cpu')
        elif sys.platform == 'darwin' and set(self.download_keys) <= MAC_GPU_INSTALL_KEYS:
            self.start_button.setProperty('platformPrepare', 'mac-gpu')
        self.start_button.setObjectName("workshopPrimary")
        self.start_button.clicked.connect(self.start)
        actions.addWidget(self.start_button)
        # P0-7: "关闭窗口" must not stop a running download. Provide explicit pause control.
        self.close_button = QPushButton("关闭窗口（后台继续）")
        self.close_button.setObjectName("workshopSecondary")
        self.close_button.clicked.connect(self._hide_without_stopping)
        actions.addWidget(self.close_button)
        # Explicit pause control (only visible while running)
        self.pause_button = QPushButton("暂停下载")
        self.pause_button.setObjectName("workshopSecondary")
        self.pause_button.setVisible(False)
        self.pause_button.clicked.connect(self._request_pause)
        actions.addWidget(self.pause_button)
        layout.addLayout(actions)
        apply_ui_language(self, language)
        self._refresh_view()


    def _rebuild_runtime(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self.operation='prepare'
        self._repair_requested = self.model.key!='mfa_aligner'
        self._finished_ok = False
        self.start()

    def _copy_diagnostic(self):
        from PySide6.QtWidgets import QApplication
        if self._diagnostic_report is not None:
            QApplication.clipboard().setText(json.dumps(self._diagnostic_report, ensure_ascii=False, indent=2))

    def _export_deployment_diagnostic(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self, tr('导出部署诊断'), '2ByteASR-deployment.zip', 'ZIP (*.zip)')
        if path:
            self.export_deployment_diagnostic(path)

    def export_deployment_diagnostic(self, path):
        import zipfile
        from .download_diagnostics import redact
        from ..diagnostics.build_identity import load_build_identity
        from ..runtime_paths import get_runtime_paths
        data = dict(job_id=self._journal.job_id if self._journal else '', phase=self._phase,
                    models=self.download_keys, source=self.source_combo.currentData(),
                    build=load_build_identity().to_dict(), runtime=str(get_runtime_paths().managed_runtime_root),
                    next_action='请将此 ZIP 发给开发者；包含部署状态和路径，不含 API Key 或字幕正文。')
        with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('summary.json', json.dumps(redact(data), ensure_ascii=False, indent=2))
            archive.writestr('output.log', redact(self.log.toPlainText()))
            if self._journal and self._journal.path.is_file():
                archive.writestr('events.jsonl', self._journal.path.read_text('utf8'))

    def _check_download(self):
        from ..runtime_paths import get_runtime_paths
        model_root = get_runtime_paths().model_root
        mode = str(self.source_combo.currentData() or 'AUTO')
        self._diagnostic_cancel.clear()
        self.check_download_button.setEnabled(False)
        self.check_download_button.setText('正在检查…')
        def work():
            try:
                from .model_download_diagnostic import check_downloads
                report = check_downloads(self.root, model_root, self.download_keys, mode, cancel=self._diagnostic_cancel, all_files=True)
            except Exception as exc:
                from .download_diagnostics import redact
                report = dict(error=redact(str(exc)), upload=False)
            from shiboken6 import isValid
            if isValid(self):
                self.diagnostic_finished.emit(report)
        threading.Thread(target=work, name='model-download-diagnostic', daemon=True).start()

    def _diagnostic_complete(self, report):
        from ..runtime_paths import user_data_root
        self._diagnostic_report = report
        self.check_download_button.setEnabled(True)
        self.check_download_button.setText('检查模型下载')
        self.copy_diagnostic_button.setEnabled(True)
        directory = user_data_root() / 'diagnostics'
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / ('model-download-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.json')
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
            self.log.appendPlainText('诊断已保存：' + str(path))
        except OSError as exc:
            self.log.appendPlainText('诊断保存失败；仍可点击“复制诊断”：' + str(exc))
        for model in report.get('models', []):
            for source in model['sources']:
                for probe in source['probes']:
                    status = '文件前缀可读取（未完成下载）' if probe['status']=='PASS' else str(probe['status'])
                    self.log.appendPlainText(f"[来源检查] {model['key']} · {source['mode']} · {probe['file']}：{status} " + str(probe.get('category','')))
        for probe in report.get('bootstrap', []):
            status = '来源前缀可读取（尚未安装或验证环境）' if probe['status']=='PASS' else str(probe['status'])
            self.log.appendPlainText(f"[来源检查] {probe['stage']}：{status} " + str(probe.get('category','')))
        if report.get('error'):
            self.log.appendPlainText('自检未完成：' + report['error'])
        self.log.appendPlainText('检查只读取受限大小的文件前缀，不代表完整下载、安装或推理通过；报告未上传。')
        self.log_toggle.setChecked(True)

    def start(self):
        if self._finished_ok:
            self.close()
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        from ..runtime_paths import get_runtime_paths, model_folder_name
        from .model_associations import is_model_detached
        paths = get_runtime_paths()
        lock = _load_lock(self.root)
        detached = [key for key in self.download_keys if is_model_detached(
            paths.model_root / model_folder_name(str((lock.get('models', {}).get(key) or {}).get('path', key))))]
        if detached:
            self._finish_with_error(tr('模型外部目录已解除关联。请在模型存储管理中选择受管存储位置，或重新关联原目录后再下载；不会覆盖已解除关联的外部文件。'))
            return
        if set(self.download_keys) & MLX_DOWNLOAD_KEYS and not _host_platform_tag() == 'darwin-arm64':
            self._finish_with_error(tr('MLX 模型只能在 Apple Silicon（M 系列芯片）的 Mac 上使用；没有开始下载。'))
            return
        if sys.platform == 'darwin':
            from ..system.macos_compatibility import compatibility_problem
            role = 'mlx' if set(self.download_keys) & MLX_DOWNLOAD_KEYS else 'moss' if 'moss' in self.download_keys else 'main'
            problem = compatibility_problem(role, system=sys.platform)
            if problem:
                self._finish_with_error(problem)
                return
            mac_gpu = bool(self.download_keys) and set(self.download_keys) <= MAC_GPU_INSTALL_KEYS
            if mac_gpu and _host_platform_tag() != 'darwin-arm64':
                self._finish_with_error(tr('MOSS 与 FireRed 需要 Apple 芯片（M 系列）Mac 的 GPU；这台 Mac 没有，没有开始下载。'))
                return
            if (self.download_keys != ('sensevoice',) and not set(self.download_keys) <= MLX_DOWNLOAD_KEYS
                    and not mac_gpu):
                from ..system.platform_macos import macos_copy
                self._finish_with_error(macos_copy(
                    '本次 macOS 实验支持 SenseVoice CPU、MLX、MOSS 与 FireRed；其他本地模型尚未完成原生适配。',
                    'This macOS build supports SenseVoice CPU, MLX, MOSS and FireRed. Other local models are not yet adapted.',
                    '今回の macOS 版は SenseVoice CPU・MLX・MOSS・FireRed に対応しています。他のローカルモデルは未対応です。'))
                return
        elif os.name != "nt":
            self.log.appendPlainText(
                "The automatic model workshop installer requires Windows. "
                "For the macOS experiment use scripts/macos_prepare_runtime.py "
                "and scripts/macos_prepare_model.py for SenseVoice CPU. "
                "No Windows installer was started."
            )
            return
        self._finished_ok = False
        import time
        self._operation_timeout=False
        self._started_at = time.monotonic()
        from .download_activity import ProcessTreeProbe
        self._activity.reset(self._started_at, time.time())
        self._probe = ProcessTreeProbe()
        self._failure_text = ''
        self._last_view_refresh = 0.0
        self.headline.setText(f"Preparing {self.display_name}" if current_language() == "en"
                              else ui_literal("正在准备 {name}", current_language()).format(name=self.display_name))
        from ..system.deployment import DeploymentJournal
        from ..runtime_paths import user_data_root
        previous_job = self._journal.job_id if self._journal else ''
        trigger = ('explicit_repair' if self._repair_requested else
                   'resume_after_pause' if self._paused else
                   'retry_after_failure' if previous_job else
                   getattr(self, '_launch_origin', 'user_model_workshop'))
        self._journal = DeploymentJournal(user_data_root()/'logs/deployment',
            source=str(self.source_combo.currentData() or 'AUTO'), models=self.download_keys)
        self._journal.record('entry',trigger=trigger,previous_job=previous_job)
        self._stage_started = self._started_at
        self._last_log_at = 0.0
        self._phase = 'preparing'
        self._output_buffer = ''
        self._files_seen.clear()
        self._current_file = ''
        self._paused = False
        self._result_sound_played = False
        self.progress.setRange(0, 0)
        language = current_language()
        bind_text(self.progress_status, translate('正在准备下载来源…', language))
        self.start_button.show()
        self.source_combo.setEnabled(False)
        self.start_button.setEnabled(False)
        self.rebuild_runtime_button.setVisible(False)
        bind_text(self.start_button, translate('正在下载…', language))
        bind_text(self.close_button, translate('关闭窗口（后台继续）', language))
        self.pause_button.setVisible(True)
        bind_text(self.pause_button, translate('暂停下载', language))
        if sys.platform == 'darwin':
            if set(self.download_keys) <= MLX_DOWNLOAD_KEYS:
                self._start_macos_mlx()
            elif set(self.download_keys) <= MAC_GPU_INSTALL_KEYS:
                self._start_macos_local()
            else:
                self._start_macos_cpu()
            return
        script = self.root / "scripts" / "download_models.ps1"
        powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        program = str(powershell if powershell.is_file() else "powershell.exe")
        arguments = [
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-Yes",
            "-Only",
            ",".join(self.download_keys),
            "-Source",
            str(self.source_combo.currentData() or "AUTO"),
        ]
        if self._repair_requested:
            arguments.append('-RepairRuntime')
            self._repair_requested = False
        self.log.appendPlainText(
            f"[模型工坊] 开始准备 {self.display_name}：{'、'.join(self.download_keys)}\n"
        )
        self.process.setWorkingDirectory(str(self.root))
        from ..system.deployment import managed_environment
        environment = QProcessEnvironment()
        for key, value in managed_environment(runtime=paths.managed_runtime_root).items():
            environment.insert(key, value)
        environment.insert('TWOBYTEASR_DEPLOY_JOB_ID', self._journal.job_id)
        if self.model.key == 'haas_ja':
            environment.insert('TWOBYTEASR_HAAS_DEVICE', getattr(self, 'haas_device', 'cpu'))
            environment.insert('TWOBYTEASR_HAAS_PROGRAM', sys.executable)
            if not getattr(sys, 'frozen', False):
                environment.insert('TWOBYTEASR_HAAS_ENTRY_SCRIPT', str(self.root / 'quick_start.py'))
        environment.insert("PYTHONUTF8", "1")
        environment.insert("PYTHONIOENCODING", "utf-8")
        try:
            from twobyteasr.runtime_paths import MODEL_ROOT_ENV, RUNTIME_ROOT_ENV, get_runtime_paths

            environment.insert(MODEL_ROOT_ENV, str(get_runtime_paths().model_root))
            # setup_managed_backend.ps1 installs runtimes here (2026-10-17).
            environment.insert(RUNTIME_ROOT_ENV, str(get_runtime_paths().managed_runtime_root))
        except Exception:
            pass
        try:
            if self.operation == 'haas_import':
                program = sys.executable
                arguments = ['--prepare-haas', '--model', self.model.download_key,
                             '--device', self.haas_device, '--import-file', str(self.haas_import_file)]
                if not getattr(sys, 'frozen', False):
                    arguments[:0] = ['-B', str(self.root / 'quick_start.py')]
                self.source_combo.setVisible(False)
            elif self.operation=='verify':
                if self.model.key == 'haas_ja':
                    program = sys.executable
                    arguments = ['--prepare-haas', '--model', self.model.download_key,
                                 '--device', self.haas_device, '--verify']
                    if not getattr(sys, 'frozen', False):
                        arguments[:0] = ['-B', str(self.root / 'quick_start.py')]
                elif self.model.key=='mfa_aligner':
                    from ..recognition import mfa_aligner
                    program=str(mfa_aligner.runtime_python() or '')
                    if not program:raise RuntimeError('MFA 独立环境未准备完成')
                    activated=mfa_aligner.runtime_environment(mfa_aligner.runtime_prefix(),{k:environment.value(k) for k in environment.keys()})
                    for k,v in activated.items():environment.insert(k,str(v))
                else:
                    from ..recognition.asr import _main_worker_python
                    program=str(_main_worker_python())
                if self.model.key != 'haas_ja':
                    arguments=['-I','-X','utf8',str(self.root/'scripts/validate_prepared_model.py'),'--root',str(self.root),'--model',str(self.model.download_key)]
                    if sys.platform == 'darwin':
                        arguments.insert(1, '-B')
                self._phase='loading'
                bind_text(self.headline,'验证 {value0}',value0=self.display_name)
                bind_text(self.progress_status,'正在验证本机可用性…')
                self.source_combo.setVisible(False)
        except (OSError,RuntimeError,ValueError) as exc:
            self._finish_with_error(str(exc));return
        self.process.setProcessEnvironment(environment)
        self.process.start(program, arguments)
        if not hasattr(self,'_deadline_timer'):
            self._deadline_timer=QTimer(self);self._deadline_timer.setSingleShot(True)
            self._deadline_timer.timeout.connect(self._operation_timed_out)
        self._deadline_timer.start(600000 if self.operation=='verify' else 7200000)
        if not self.process.waitForStarted(5000):
            self._finish_with_error("无法启动模型下载器。请运行“配置或修复 2ByteASR”后重试。")
        else:
            from .model_state_events import task_transition
            task_transition(self,self.download_keys,self._phase,active=True,operation=self.operation)
            self._refresh_view()  # not "未开始" until the 1-second clock ticks (2026-10-22)

    def _start_macos_mlx(self):
        from twobyteasr.runtime_paths import get_runtime_paths, user_data_root
        from twobyteasr.system.processes import sanitized_child_environment
        arguments = ['--macos-prepare-mlx', '--root', str(self.root), '--models',
                     str(get_runtime_paths().model_root), '--keys', ','.join(self.download_keys),
                     '--source', str(self.source_combo.currentData() or 'AUTO')]
        program = sys.executable
        if not getattr(sys, 'frozen', False):
            arguments.insert(0, str(self.root / 'scripts/macos_launch.py'))
        environment = QProcessEnvironment()
        for key, value in sanitized_child_environment().items():
            environment.insert(key, value)
        environment.insert('PYTHONUTF8', '1')
        environment.insert('PYTHONIOENCODING', 'utf-8')
        environment.insert('_PYI_RESET_ENVIRONMENT', '1')
        self.process.setProcessEnvironment(environment)
        user_data_root().mkdir(parents=True, exist_ok=True)
        self.process.setWorkingDirectory(str(user_data_root()))
        self.log.appendPlainText('[模型工坊] 准备 Apple Silicon MLX 运行库与模型：' + '、'.join(self.download_keys))
        self.process.start(program, arguments)
        if not self.process.waitForStarted(5000):
            self._finish_with_error('无法启动 MLX 准备进程；已有运行库和模型文件保持。')

    def _start_macos_local(self):
        """MOSS / FireRed: private PyTorch runtimes + locked models, checked on the Apple GPU."""
        from twobyteasr.runtime_paths import get_runtime_paths, user_data_root
        from twobyteasr.system.processes import sanitized_child_environment
        arguments = ['--macos-prepare-local', '--root', str(self.root), '--models',
                     str(get_runtime_paths().model_root), '--keys', ','.join(self.download_keys),
                     '--source', str(self.source_combo.currentData() or 'AUTO')]
        program = sys.executable
        if not getattr(sys, 'frozen', False):
            arguments.insert(0, str(self.root / 'scripts/macos_launch.py'))
        environment = QProcessEnvironment()
        for key, value in sanitized_child_environment().items():
            environment.insert(key, value)
        environment.insert('PYTHONUTF8', '1')
        environment.insert('PYTHONIOENCODING', 'utf-8')
        environment.insert('_PYI_RESET_ENVIRONMENT', '1')
        self.process.setProcessEnvironment(environment)
        user_data_root().mkdir(parents=True, exist_ok=True)
        self.process.setWorkingDirectory(str(user_data_root()))
        self.log.appendPlainText(tr('[模型工坊] 准备 Apple 芯片 GPU（MPS）运行库与模型：') + '、'.join(self.download_keys)
                                 + tr('；首次需要联网下载运行库（约 1–3 GB）和模型，完成后会在这台 Mac 上实际试跑一次。'))
        self.process.start(program, arguments)
        if not self.process.waitForStarted(5000):
            self._finish_with_error(tr('无法启动 Mac 准备进程；已有运行库和模型文件保持。'))

    def _start_macos_cpu(self):
        from twobyteasr.runtime_paths import get_runtime_paths, user_data_root
        from twobyteasr.system.processes import sanitized_child_environment
        arguments = ['--macos-prepare-cpu', '--root', str(self.root), '--models',
                     str(get_runtime_paths().model_root), '--source', str(self.source_combo.currentData() or 'AUTO')]
        if getattr(sys, 'frozen', False):
            program = sys.executable
        else:
            program = sys.executable
            arguments.insert(0, str(self.root / 'scripts/macos_launch.py'))
        environment = QProcessEnvironment()
        for key, value in sanitized_child_environment().items():
            environment.insert(key, value)
        environment.insert('PYTHONUTF8', '1')
        environment.insert('PYTHONIOENCODING', 'utf-8')
        environment.insert('_PYI_RESET_ENVIRONMENT', '1')
        self.process.setProcessEnvironment(environment)
        user_data_root().mkdir(parents=True, exist_ok=True)
        self.process.setWorkingDirectory(str(user_data_root()))
        from ..system.platform_macos import macos_copy
        self.log.appendPlainText(macos_copy(
            '[模型工坊] 准备私有原生 CPU 运行库并校验 SenseVoice；首次使用需要联网。',
            '[Model Workshop] Preparing a private native CPU runtime and verifying SenseVoice. Initial preparation requires Internet access.',
            '[モデル工房] 専用 CPU 実行環境と SenseVoice を準備・検証します。初回はインターネット接続が必要です。'))
        self.process.start(program, arguments)
        if not self.process.waitForStarted(5000):
            self._finish_with_error('无法启动 Mac 原生准备进程；已有运行库和模型文件保持。')

    def _read_output(self):
        raw = bytes(self.process.readAllStandardOutput())
        if raw:
            import time
            self._last_log_at = time.monotonic()
            decoded = raw.decode("utf-8", errors="replace")
            self._output_buffer += decoded
            lines = self._output_buffer.split("\n")
            self._output_buffer = lines.pop()
            from .download_diagnostics import redact
            clean_lines = [redact(line.rstrip('\r')) for line in lines]
            # Follow the tail only while the reader is at the bottom: scrolling
            # up to read earlier lines must not be pulled back by every new
            # line (user report 2026-10-14, MOSS download). Same rule as the
            # run log (ui.append_log_html_keep_left).
            vertical = self.log.verticalScrollBar()
            previous = vertical.value()
            follow_tail = previous >= vertical.maximum() - 2
            now, wall = time.monotonic(), time.time()
            for line in clean_lines:
                if self._journal:
                    self._journal.record('output', line=line)
                self._activity.feed(line, now, wall)
                self._handle_progress_line(line)
            if now - getattr(self, '_last_view_refresh', 0.0) >= 0.25:
                self._refresh_view(now)
            # The PyTorch download reports every second; its readable [PyTorch]
            # lines stay in the log, the machine lines only drive the progress.
            clean_lines = [line for line in clean_lines if not line.startswith(_RUNTIME_DOWNLOAD_MARKER)]
            if clean_lines:
                # Buffer whole lines before redaction: credentials can span pipe reads.
                # A separate cursor appends without moving the reader's selection.
                tail = QTextCursor(self.log.document())
                tail.movePosition(QTextCursor.MoveOperation.End)
                tail.insertText('\n'.join(clean_lines) + '\n')
            if follow_tail:
                vertical.setValue(vertical.maximum())
                # 下载 URL 行很长：追尾时横向钉在第 0 列（与运行日志同族问题）。
                from ..app.ui import keep_log_view_at_left

                keep_log_view_at_left(self.log)
            else:
                vertical.setValue(previous)

    def _refresh_activity_clock(self):
        from .model_state_events import task_transition
        if self.process.state()!=QProcess.ProcessState.NotRunning:
            task_transition(self,self.download_keys,self._phase,active=True,operation=getattr(self,'operation','prepare'))
        if not self._started_at:
            return
        import time
        now = time.monotonic()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            # CPU and disk activity of the whole installer tree: tells a busy
            # silent step (unpacking, hashing, loading) from a hung one.
            self._activity.tick(now, self._probe.sample(self.process.processId(), now))
        self._refresh_view(now)

    def _modelscope_ok(self) -> bool:
        cached = getattr(self, '_modelscope_cache', None)
        if cached is None:
            try:
                from twobyteasr.download_sources import modelscope_declared
                from twobyteasr.repository_download import effective_spec, load_model_sources
                models = _load_lock(self.root).get('models', {})
                # Same view as the downloader: pins in model_download_sources.json count.
                pins = load_model_sources(Path(self.root) / 'scripts' / 'model_download_sources.json')
                cached = all(modelscope_declared(effective_spec(key, models.get(key) or {}, pins))
                             for key in self.download_keys)
            except Exception:
                cached = True
            self._modelscope_cache = cached
        return cached

    def _refresh_view(self, now: float | None = None) -> None:
        """Redraw steps, the current-task card, the notice and recent events (2026-10-21)."""
        import time
        now = time.monotonic() if now is None else now
        self._last_view_refresh = now
        activity = self._activity
        running = self.process.state() != QProcess.ProcessState.NotRunning
        assessment = activity.assess(now, running=running, paused=self._paused and not running,
                                     mode=str(self.source_combo.currentData() or 'AUTO'),
                                     modelscope_ok=self._modelscope_ok(), failure=self._failure_text)
        self._assessment = assessment
        tone = assessment.tone
        self.health_pill.setText(str(assessment.pill))
        if self.health_pill.property('tone') != tone:
            self.health_pill.setProperty('tone', tone)
            self.health_pill.style().unpolish(self.health_pill)
            self.health_pill.style().polish(self.health_pill)
        self.step_track.set_rows(activity.step_rows(now), {'warn': 'warn', 'bad': 'bad'}.get(tone, 'accent'))
        for widget in (self.task_title, self.task_figures, self.task_source):
            widget.setVisible(running)
        self.progress_status.setVisible(not running)
        # A failure is explained once, in the notice; the card would only repeat it.
        self.task_card.setVisible(assessment.level != 'failed')
        if running:
            self.task_title.setText(str(activity.task_title()))
            fraction = activity.task_fraction()
            self.task_bar.setVisible(fraction is not None)
            if fraction is not None:
                self.task_bar.setValue(int(round(fraction * 1000)))
            figures = '\n'.join(str(line) for line in (activity.figures(now), activity.weights_line()) if line)
            self.task_figures.setText(figures)
            self.task_figures.setVisible(bool(figures))
            source = str(activity.source_line())
            self.task_source.setText(source)
            self.task_source.setVisible(bool(source))
            if activity.last_line:
                from .download_activity import duration_text
                age = now - activity.last_line_at
                when = tr('刚刚') if age < 1 else tr('{age}前', age=duration_text(age))
                text = str(tr('最新输出（{when}）：{line}', when=when, line=activity.last_line))
                self.task_output.setText(text)
                self.task_output.setToolTip(activity.last_line)
            self.task_output.setVisible(bool(activity.last_line))
        else:
            self.task_output.setVisible(False)
            self.task_bar.setVisible(False)
        started = bool(self._started_at)
        values, _kind = activity.graph()
        self.activity_graph.set_values(values, {'bad': 'bad', 'warn': 'warn'}.get(tone, 'good'))
        self.activity_graph.setVisible(started and running)
        from .download_activity import duration_text
        if running:
            parts = [str(part) for part in activity.activity_parts(now)]
            elapsed = duration_text(now - self._started_at)
            if sys.platform == 'darwin':
                parts.insert(0, str(tr('已用 {elapsed}', elapsed=elapsed)))
            else:
                index, count = activity.step_position()
                self.note_label.setText(str(tr('已用 {elapsed} · 第 {index}/{count} 步 · 关闭窗口后下载在后台继续，中断后可断点续传',
                                               elapsed=elapsed, index=index, count=count)))
            self.activity_status.setText('  ·  '.join(parts))
            for index, label in enumerate(self._activity_part_labels):
                if index < len(parts):
                    label.setText(('·  ' if index else '') + parts[index])
                label.setVisible(index < len(parts))
        elif started:
            spent = duration_text((getattr(self, '_finished_at', 0.0) or now) - self._started_at)
            self.activity_status.setText(str(tr('共用时 {elapsed}', elapsed=spent)))
            if sys.platform != 'darwin':
                self.note_label.setText(str(tr('共用时 {elapsed}；已下载并校验的文件都会保留，下次准备会从断点继续。', elapsed=spent))
                                        if assessment.level in {'failed', 'paused'} else self._note_text)
        self.activity_status.setVisible(started and not running)
        if not running:
            for label in self._activity_part_labels:
                label.hide()
        if assessment.notice:
            notice_tone = {'bad': 'bad', 'warn': 'warn'}.get(tone, 'info')
            if self.notice.property('tone') != notice_tone:
                self.notice.setProperty('tone', notice_tone)
                for widget in (self.notice, self.notice_title):
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
            self.notice_title.setText(str(assessment.headline))
            self.notice_where.setText(str(assessment.where))
            self.notice_where.setVisible(bool(assessment.where))
            self.notice_body.setText(str(assessment.why))
            self.notice_body.setVisible(bool(assessment.why))
            self._set_notice_actions(assessment.actions)
            appeared = self.notice.isHidden() or self._notice_level != assessment.level
            self._notice_level = assessment.level
            self.notice.show()
            if appeared:
                QTimer.singleShot(0, lambda: self.body_scroll.ensureWidgetVisible(self.notice, 0, 0))
        else:
            self._notice_level = ''
            self.notice.hide()
        events = activity.events_tail(len(self._event_rows))
        for index, (stamp, dot, text) in enumerate(self._event_rows):
            event = events[index] if index < len(events) else None
            for widget in (stamp, dot, text):
                widget.setVisible(event is not None)
            if event is None:
                continue
            stamp.setText(datetime.fromtimestamp(event.wall).strftime('%H:%M:%S'))
            text.setText(event.text)
            for widget in (dot, text):
                if widget.property('tone') != event.tone:
                    widget.setProperty('tone', event.tone)
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
        self.events_empty.setVisible(not events)

    def _set_notice_actions(self, actions) -> None:
        actions = tuple(actions)
        if actions == self._notice_actions:
            return
        self._notice_actions = actions
        while self.notice_buttons.count():
            item = self.notice_buttons.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for action in actions:
            if action.startswith('switch:'):
                from twobyteasr.download_sources import SOURCE_LABELS
                mode = action.split(':', 1)[1]
                button = QPushButton(tr('改用 {label} 继续', label=translate(SOURCE_LABELS.get(mode, mode))))
                button.setObjectName('workshopPrimary')
                button.setToolTip(tr('先停止当前任务，再用这个来源从断点继续；已下载并校验的文件都会保留。'))
            else:
                button = QPushButton({'export': tr('导出部署诊断'), 'log': tr('查看原始日志'),
                                      'pause': tr('暂停下载')}.get(action, action))
                button.setObjectName('workshopSecondary')
            button.setProperty('noticeAction', action)
            button.clicked.connect(lambda _checked=False, value=action: self._notice_action(value))
            self.notice_buttons.addWidget(button)

    def _notice_action(self, action: str) -> None:
        if action.startswith('switch:'):
            self._switch_source_and_resume(action.split(':', 1)[1])
        elif action == 'export':
            self._export_deployment_diagnostic()
        elif action == 'log':
            self.log_toggle.setChecked(True)
            QTimer.singleShot(0, lambda: self.body_scroll.ensureWidgetVisible(self.log))
        elif action == 'pause':
            self._request_pause()

    def _switch_source_and_resume(self, mode: str) -> None:
        """Stop the current run and continue with another source; verified files stay."""
        index = self.source_combo.findData(mode)
        if index < 0:
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._resume_with_source = mode
            self.log.appendPlainText(f'[模型工坊] 改用 {mode} 继续：先停止当前任务，已下载的部分保留。')
            self._request_pause()
            return
        self.source_combo.setCurrentIndex(index)
        self._finished_ok = False
        self.start()

    def background_summary(self) -> str:
        """Step, measured percent and health for the workshop page while the window is hidden."""
        import time
        return str(self._activity.background_summary(time.monotonic(), getattr(self, '_assessment', None)))

    def _handle_progress_line(self, line: str):
        from ..system.deployment import MARKER
        if line.startswith(MARKER):
            try:
                payload = json.loads(line[len(MARKER):])
            except (ValueError, TypeError): return
            phase = payload.get('phase', '')
            state = payload.get('state', '')
            if not payload.get('component') and state in {'waiting','done'}:
                return  # Parent supervisor events must not replace a child's current stage.
            names = {'tools_preparing':'正在准备安装工具', 'waiting_for_lock':'正在等待另一项环境准备',
                     'interpreter_preparing':'正在准备专用 Python', 'environment_building':'正在创建专用运行环境',
                     'dependencies_installing':'正在下载或安装依赖', 'environment_checking':'正在检查执行环境',
                     'runtime_ready':'运行环境已就绪，准备模型文件'}
            if phase in names and state in {'start','waiting','done','failed'}:
                import time
                if phase != self._phase:
                    self._stage_started = time.monotonic()
                self._phase = phase
                self.progress.setRange(0, 0)
                detail = str(payload.get('component') or '')
                if payload.get('downloaded') is not None:
                    detail += ' · '+tr('已下载 {size}',size=_size_text(int(payload['downloaded'])))
                self.progress_status.setText(tr(names[phase]) + (' · '+detail if detail else ''))
                if state == 'failed': self.progress_status.setText(tr('准备失败')+' · '+str(payload.get('reason') or detail))
            return
        if line.startswith(_RUNTIME_DOWNLOAD_MARKER):
            try:
                payload = json.loads(line[len(_RUNTIME_DOWNLOAD_MARKER):])
            except json.JSONDecodeError:
                return
            if isinstance(payload, dict):
                self._show_runtime_download(payload)
            return
        state = self._download_state()
        if line.startswith("[2BYTEASR_CACHE] "):
            try:
                payload = json.loads(line[len("[2BYTEASR_CACHE] "):])
            except json.JSONDecodeError:
                return
            name = str(payload.get("file") or "")
            state['done'][(state['model_seq'], name)] = int(payload.get("bytes") or 0)
            state['note'] = tr('已沿用校验过的文件：{name}（不重新下载）', name=name)
            state['note_kind'] = 'cache'
            self.progress_status.setText("\n".join(item for item in (self._overall_progress_line(), self._source_detail_line()) if item))
            return
        if '次中断（已有进展' in line or line.lstrip().startswith('[恢复分片]'):
            state['resumes'] += 1
            state['note'] = tr('网络中断，已从断点续传（第 {count} 次），已下载的部分不会重下', count=state['resumes'])
            return
        if line.startswith('[重试] '):
            state['resumes'] += 1
            state['note'] = tr('来源暂时没有响应，稍后自动重试（第 {count} 次），已下载的部分保留', count=state['resumes'])
            self.progress_status.setText("\n".join(item for item in (self._overall_progress_line(), self._source_detail_line()) if item))
            return
        # Structured file marker emitted by downloaders: reveals the real filename immediately
        if line.startswith("[2BYTEASR_FILE] "):
            try:
                payload = json.loads(line[len("[2BYTEASR_FILE] "):])
            except Exception:
                return
            fname = str(payload.get("file") or "").strip()
            if payload.get("phase") == "downloading" and self._phase != "weights_downloading":
                import time
                self._phase = "weights_downloading"
                self._stage_started = time.monotonic()
            fsize = int(payload.get("size") or 0)
            idx = payload.get("index")
            tot = payload.get("total")
            if fname and isinstance(idx, int):
                state['file_key'] = (state['model_seq'], fname)
                if state.get('note_kind') == 'cache':
                    state.update(note='', note_kind='')  # the reuse note belonged to an earlier file
            if fname:
                if not self._files_seen or self._files_seen[-1] != fname:
                    self._files_seen.append(fname)
                self._current_file = fname
                self._total_bytes_hint = fsize
                # The downloader repeats each file with only name and size; the
                # repository marker before it already set "file i / n".
                if isinstance(idx, int) and idx > 0:
                    self._overall_file_index = idx
                elif 'size' not in payload:
                    self._overall_file_index = max(1, len(self._files_seen))
                if isinstance(tot, int) and tot > 0:
                    self._overall_file_total = tot
                elif 'size' not in payload:
                    self._overall_file_total = max(self._overall_file_total, len(self._files_seen))
                # Emit a log line for visibility
                self.log.appendPlainText(f"正在下载：{fname}")
                # Update status line right away with file context
                self._update_real_progress_ui(0, 0, 0, phase="start")
            return

        source_marker = "[2BYTEASR_SOURCE] "
        if line.startswith(source_marker):
            try:
                payload = json.loads(line[len(source_marker):])
            except json.JSONDecodeError:
                return
            label = (payload.get("label") or _SOURCE_NAMES.get(str(payload.get("mode") or ""))
                     or payload.get("mode") or "下载源")
            host = payload.get("host") or ""
            status = payload.get("status") or ""
            attempt = payload.get("attempt")
            total = payload.get("total")
            # Events carrying a URL are the downloader's per-file attempts; only the
            # repository-level events (no URL) say which source the model uses.
            per_file = bool(payload.get('url'))
            if per_file:
                pass
            elif status == 'trying':
                if attempt == 1:
                    state['model_seq'] += 1
                state.update(source=str(label), host=str(host), attempt=int(attempt or 0), total=int(total or 0), note='')
            elif status == 'failed':
                state['failed'].append((str(label), str(payload.get('category') or '')))
            elif status == 'selected':
                state.update(source=str(label), host=str(host), verified=True,
                             note=tr('全部文件已通过 SHA-256 校验，与锁定版本一致'))
            if not per_file and status == 'trying' and attempt and int(attempt) > 1 and state['failed']:
                previous, category = state['failed'][-1]
                language = current_language()
                reason = tr(_SOURCE_FAILURE_REASONS.get(category, '未完成'))
                bind_text(self.progress_status, '{previous} 没有完成（{reason}），自动改试 {label}{host} · 第 {attempt}/{total} 个来源',
                          previous=tr(previous), reason=reason, label=tr(str(label)),
                          host=(f' ({host})' if language == 'en' else f'（{host}）') if host else '', attempt=attempt, total=total)
                return
            host_bit = f"（{host}）" if host else ""
            language = current_language()
            if language == "en":
                host_bit = f" ({host})" if host else ""
            if status == "selected":
                (bind_text(self.progress_status, f'Selected {label}{host_bit}') if language == 'en' else bind_text(self.progress_status, '已选用 {value0}{value1}', value0=label, value1=host_bit))
            elif status == 'skipped':
                bind_text(self.progress_status, '跳过 {label}：{value1}', label=label, value1=payload.get('detail', tr('版本不匹配')))
            elif status == "unavailable":
                (bind_text(self.progress_status, f'{label}{host_bit} does not host this file') if language == 'en' else bind_text(self.progress_status, '{value0}{value1} 没有该文件', value0=label, value1=host_bit))
            elif attempt and total and int(total) > 1:
                (bind_text(self.progress_status, f'Automatic fallback {attempt}/{total}: trying {label}{host_bit}') if language == 'en' else bind_text(self.progress_status, '自动回退 {value0}/{value1}：正在尝试 {value2}{value3}', value0=attempt, value1=total, value2=label, value3=host_bit))
            else:
                (bind_text(self.progress_status, f'Downloading from {label}{host_bit}') if language == 'en' else bind_text(self.progress_status, '正在从 {value0}{value1} 下载', value0=label, value1=host_bit))
            return
        phase_marker = "[2BYTEASR_PHASE] "
        if line.startswith(phase_marker):
            try:
                payload = json.loads(line[len(phase_marker):])
            except json.JSONDecodeError:
                return
            phase = str(payload.get("phase") or "")
            if phase != self._phase:
                import time
                self._stage_started = time.monotonic()
            self._phase = phase
            label = {
                "tools_preparing": "正在准备应用私有工具…",
                "waiting_for_lock": "正在等待另一项环境准备（最多 60 秒）…",
                "environment_checking": "正在检查执行环境…",
                "preparing": "正在准备…",
                "weights_downloading": "正在下载模型权重…",
                "weights_ready": "权重已就绪，正在检查 Runtime 与 Adapter…",
                "runtime_installing": "正在准备专用运行环境，尚未下载模型权重…",
                "interpreter_preparing": "正在准备应用私有 Python…",
                "dependencies_installing": "正在安装所选模型的独立依赖…",
                "model_loading": "权重已校验，正在实际加载模型…",
                "files_verifying": "正在校验必需文件与锁定版本…",
                "model_forward": "正在验证设备张量运算与模型前向…",
                "inference_verifying": "正在运行本地人声样本验证…",
                "runtime_ready": "运行环境已就绪，正在准备模型文件…",
                "adapter_verifying": "Adapter 验证中…",
                "ready": "模型已安装 · 可使用",
                "downloading": "正在下载模型权重…",
                "environment": "正在安装所选模型的独立依赖…",
                "loading": "权重已校验，正在实际加载模型…",
                "completed": "模型已安装 · 可使用" if payload.get('inference_success') else "权重完整 · 推理待验证",
            }.get(phase)
            if label:
                self.progress_status.setText(label)
            if phase in {'environment','loading','waiting_for_lock','tools_preparing','interpreter_preparing',
                         'dependencies_installing','environment_checking','runtime_ready','model_loading',
                         'files_verifying','inference_verifying'}:self.progress.setRange(0,0)
            if phase=='completed' and payload.get('inference_success'):self._phase='ready'
            if payload.get('file'):
                done, total = int(payload.get('downloaded', 0)), int(payload.get('total', 0))
                speed = float(payload.get('bytes_per_second', 0)) / (1024**2)
                self.progress_status.setText(f"{payload['file']} · {done/(1024**2):.1f}/{total/(1024**2):.1f} MiB · {speed:.1f} MiB/s")
                if total:
                    self.progress.setRange(0, 100)
                    self.progress.setValue(min(99, int(done * 100 / total)))
            return
        marker = "[2BYTEASR_PROGRESS] "
        if not line.startswith(marker):
            language = current_language()
            if line.startswith("[回退]") or line.startswith("[自动]"):
                (bind_text(self.progress_status, 'Trying download sources in order...') if language == 'en' else bind_text(self.progress_status, line.lstrip('[回退]').lstrip('[自动]').strip() or '正在按顺序尝试下载源…'))
            elif line.startswith("[下载]"):
                self.progress_status.setText(
                    "Downloading..." if language == "en" else line
                )
            elif line.startswith(('[工具] ', '[运行库] ', '[网络] ')):
                # Runtime preparation (uv, private Python, packages) reports which
                # source it is trying and why it moved on; those lines are written
                # for people, so show them (Chinese UI) instead of a generic label.
                detail = line.split('] ', 1)[1]
                path = re.search(r'[A-Za-z]:\\', detail)
                if path:  # command echoes and install paths are for the raw log only
                    detail = detail[:path.start()].strip()
                if detail and str(language).startswith('zh'):
                    self.progress_status.setText(ui_literal(detail, language))
            elif ("SHA-256" in line or "校验" in line) and self._phase in {
                    'weights_downloading', 'downloading', 'files_verifying', 'weights_ready'}:
                bind_text(self.progress_status, translate('正在校验模型文件完整性…', language))
            return
        try:
            payload = json.loads(line[len(marker):])
            phase = {'verify':'files_verifying','download':'weights_downloading'}.get(payload.get('phase'))
            if phase and phase != self._phase:
                import time
                self._stage_started = time.monotonic()
                self._phase = phase
            percent = int(round(float(payload.get("percent", 0))))
            downloaded = float(payload.get("downloaded", 0))
            total = float(payload.get("total", 0))
            speed = float(payload.get("speed", 0))
            # Optional richer fields from downloader
            if "file" in payload and not self._current_file:
                self._current_file = str(payload.get("file") or "")
            if "file_index" in payload and isinstance(payload.get("file_index"), (int, float)):
                self._overall_file_index = int(payload["file_index"]) or self._overall_file_index
            if "file_total" in payload and isinstance(payload.get("file_total"), (int, float)) and int(payload["file_total"]) > 0:
                self._overall_file_total = int(payload["file_total"]) or self._overall_file_total
        except (TypeError, ValueError, json.JSONDecodeError):
            return
        if state['file_key'] is not None:
            done = total if payload.get('phase') == 'verify' and total else downloaded
            state['done'][state['file_key']] = max(int(done), state['done'].get(state['file_key'], 0))
        self._update_real_progress_ui(downloaded, total, speed, phase=str(payload.get("phase", "download")), percent_hint=percent)

    def _update_real_progress_ui(self, downloaded: float, total: float, speed: float, *, phase: str, percent_hint: int | None = None):
        # Track speed using deltas when the downloader does not provide it
        import time as _time
        now = _time.monotonic()
        if self._last_time <= 0:
            self._last_time = now
            self._last_bytes = int(downloaded or 0)
        delta_b = max(0, int(downloaded or 0) - self._last_bytes)
        delta_t = max(0.001, now - self._last_time)
        inst_speed = (delta_b / delta_t) if delta_t > 0 else 0.0
        if speed and speed > 0:
            self._speed = speed
        else:
            # EMA smoothing
            self._speed = 0.6 * self._speed + 0.4 * inst_speed if self._speed > 0 else inst_speed
        self._last_bytes = int(downloaded or 0)
        self._last_time = now

        # Compute percent robustly
        pct = 0
        if total and total > 0:
            pct = int(round((downloaded or 0) * 100.0 / total))
        elif percent_hint is not None:
            pct = int(max(0, min(100, percent_hint)))

        self.progress.setRange(0, 100 if total and total > 0 else 0)
        if total and total > 0:
            self.progress.setValue(max(0, min(pct, 100)))

        # Compose a rich status line:
        # e.g. 正在下载 model.safetensors  (2 / 5)
        #      1.82 GB / 4.40 GB   41%   32.4 MB/s   预计剩余 ~1分12秒
        language = current_language()
        parts = []
        fname = self._current_file or ""
        if fname:
            parts.append(
                f"Downloading {fname}"
                if language == "en"
                else ui_literal("正在下载 {name}", language).format(name=fname)
            )
        if self._overall_file_total > 1:
            fi = max(1, self._overall_file_index or (len(self._files_seen) or 1))
            parts.append(
                f"File {fi} / {self._overall_file_total}"
                if language == "en"
                else ui_literal("文件 {index} / {total}", language).format(index=fi, total=self._overall_file_total)
            )
        if phase == "verify":
            bind_text(self.progress_status, translate('下载完成，正在校验 SHA-256 与固定版本…', language))
            return
        overall_line = self._overall_progress_line()
        detail_line = self._source_detail_line()

        size_part = ""
        if total and total > 0:
            d_mb = (downloaded or 0) / (1024 * 1024)
            t_mb = total / (1024 * 1024)
            size_part = f"{d_mb/1024:.2f} GiB / {t_mb/1024:.2f} GiB" if t_mb >= 1024 else f"{d_mb:.2f} MiB / {t_mb:.2f} MiB"
        elif self._total_bytes_hint > 0:
            t_mb = self._total_bytes_hint / (1024 * 1024)
            d_mb = (downloaded or 0) / (1024 * 1024)
            size_part = f"{d_mb/1024:.2f} GiB / {t_mb/1024:.2f} GiB" if t_mb >= 1024 else f"{d_mb:.2f} MiB / {t_mb:.2f} MiB"

        pct_part = f"{pct}%" if pct else ""
        spd_part = ""
        if self._speed and self._speed > 0:
            if self._speed >= 1024 ** 3:
                spd_part = f"{self._speed / (1024**3):.1f} GiB/s"
            elif self._speed >= 1024 ** 2:
                spd_part = f"{self._speed / (1024**2):.1f} MiB/s"
            elif self._speed >= 1024:
                spd_part = f"{self._speed / 1024:.1f} KiB/s"
            else:
                spd_part = f"{self._speed:.0f} B/s"

        # ETA (rough)
        eta = ""
        if total and total > 0 and self._speed and self._speed > 0:
            remain = max(0.0, total - (downloaded or 0))
            secs = int(round(remain / self._speed))
            if secs >= 3600:
                eta = (
                    f"About {secs//3600} h {(secs%3600)//60} min remaining"
                    if language == "en"
                    else ui_literal("预计剩余 {h} 小时 {m} 分", language).format(h=secs//3600, m=(secs%3600)//60)
                )
            elif secs >= 60:
                eta = (
                    f"About {secs//60} min {secs%60} sec remaining"
                    if language == "en"
                    else ui_literal("预计剩余 {m} 分 {s} 秒", language).format(m=secs//60, s=secs%60)
                )
            else:
                eta = (
                    f"About {secs} sec remaining"
                    if language == "en"
                    else ui_literal("预计剩余 {s} 秒", language).format(s=secs)
                )

        if overall_line:
            eta = ""  # the overall line carries the estimate for the whole model
        line = "  ·  ".join([p for p in [size_part, pct_part, spd_part, eta] if p])
        prefix = "  ".join(parts) if parts else (
            "Downloading" if language == "en" else ui_literal("下载中", language)
        )
        if line:
            self.progress_status.setText("\n".join(item for item in (prefix, line, overall_line, detail_line) if item))
        else:
            bind_text(self.progress_status, prefix or translate('下载中…', language))

    def _show_runtime_download(self, payload: dict):
        """PyTorch wheels that install_managed_backend.py downloads itself (2026-10-14).

        uv reports nothing while a 2-3 GB wheel downloads, so this is the only
        sign of life during the longest runtime step.
        """
        done, total = int(payload.get('downloaded') or 0), int(payload.get('total') or 0)
        package = str(payload.get('package') or 'torch')
        name = 'PyTorch' if package == 'torch' else package
        phase = str(payload.get('phase') or 'download')
        if phase == 'verify':
            self.progress.setRange(0, 0)
            lines = [tr('正在校验 {name} 的 SHA-256…', name=name)]
        elif phase == 'done':
            self.progress.setRange(0, 0)  # uv still installs after the download
            lines = [tr('{name} 已下载并通过 SHA-256 校验，继续安装运行环境…', name=name)]
        else:
            percent = min(99, int(done * 100 / total)) if total else 0
            self.progress.setRange(0, 100 if total else 0)
            if total:
                self.progress.setValue(percent)
            speed = float(payload.get('speed') or 0)
            figures = [f'{_size_text(done)} / {_size_text(total)}', f'{percent}%']
            if speed > 0:
                figures.append(f'{speed / 2**20:.1f} MB/s')
                seconds = int((total - done) / speed) if total > done else 0
                if 0 < seconds < 48 * 3600:
                    figures.append(tr('剩余约 {h} 小时 {m} 分', h=seconds // 3600, m=(seconds % 3600) // 60) if seconds >= 3600 else
                                   tr('剩余约 {m} 分 {s} 秒', m=seconds // 60, s=seconds % 60) if seconds >= 60 else tr('剩余约 {s} 秒', s=seconds))
            lines = [tr('正在下载运行环境：{name}（{index}/{count}）', name=name, index=int(payload.get('index') or 1),
                        count=int(payload.get('count') or 1)),
                     '  ·  '.join(str(item) for item in figures)]
        host = str(payload.get('host') or '')
        language = current_language()
        lines.append(tr('来源：{label}', label=tr(str(payload.get('source') or ''))) +
                     ((f' ({host})' if language == 'en' else f'（{host}）') if host else ''))
        event = payload.get('event')
        if isinstance(event, dict):
            offset = _size_text(int(event.get('offset') or 0))
            if event.get('kind') == 'switched':
                lines.append(tr('{old} 只有 {old_rate}，已改用 {new}（{new_rate}），从 {offset} 处继续',
                                old=tr(str(event.get('from') or '')), new=tr(str(event.get('to') or '')),
                                old_rate=f"{float(event.get('from_rate') or 0) / 2**20:.1f} MB/s",
                                new_rate=f"{float(event.get('to_rate') or 0) / 2**20:.1f} MB/s", offset=offset))
            elif event.get('kind') == 'trying':
                lines.append(tr('{old} 最近只有 {old_rate}，正在试用 {new}',
                                old=tr(str(event.get('from') or '')), new=tr(str(event.get('to') or '')),
                                old_rate=f"{float(event.get('from_rate') or 0) / 2**20:.1f} MB/s"))
            elif event.get('kind') == 'failed':
                lines.append(tr('{old} 未成功，已改用 {new}，从 {offset} 处继续',
                                old=tr(str(event.get('from') or '')), new=tr(str(event.get('to') or '')), offset=offset))
        self.progress_status.setText('\n'.join(str(item) for item in lines if item))

    def _download_state(self) -> dict:
        """Per-run download facts parsed from the installer's structured lines."""
        state = getattr(self, '_dl', None)
        if state is None or state.get('run') != self._started_at:
            total = 0
            try:
                models = _load_lock(self.root).get('models', {})
                total = sum(int((models.get(key) or {}).get('download_bytes') or 0) for key in self.download_keys)
            except Exception:
                total = 0
            state = self._dl = dict(run=self._started_at, model_total=total, model_seq=0, file_key=None, done={},
                                    source='', host='', attempt=0, total=0, failed=[], resumes=0,
                                    verified=False, note='')
        return state

    def _overall_progress_line(self) -> str:
        state = self._download_state()
        total = state['model_total']
        done = min(sum(state['done'].values()), total) if total else 0
        if not total or not done:
            return ''
        percent = int(done * 100 / total)
        self.progress.setRange(0, 100)
        self.progress.setValue(min(99, percent))
        remain = ''
        # Small config files finish before a speed is meaningful (a 1.6 MB file
        # at 266 B/s gave "about 5337 hours" in the 2026-10-14 mainland run).
        seconds = int((total - done) / self._speed) if self._speed and self._speed > 0 and total > done else -1
        if self._total_bytes_hint >= 8 << 20 and 0 <= seconds < 48 * 3600:
            remain = tr('剩余约 {h} 小时 {m} 分', h=seconds // 3600, m=(seconds % 3600) // 60) if seconds >= 3600 else (
                tr('剩余约 {m} 分 {s} 秒', m=seconds // 60, s=seconds % 60) if seconds >= 60 else tr('剩余约 {s} 秒', s=seconds))
        gib = 1024 ** 3
        size = f'{done / gib:.2f} / {total / gib:.2f} GiB' if total >= gib else f'{done / 1024**2:.0f} / {total / 1024**2:.0f} MiB'
        text = tr('整个模型 {size}（{percent}%）', size=size, percent=percent)
        return f'{text}  ·  {remain}' if remain else text

    def _source_detail_line(self) -> str:
        state = self._download_state()
        if not state['source']:
            return state['note']
        host = f" ({state['host']})" if state['host'] else ''
        parts = [tr('来源：{label}', label=tr(state['source'])) + host]
        if state['total'] > 1:
            parts.append(tr('第 {attempt}/{total} 个来源', attempt=state['attempt'], total=state['total']))
        if state['note']:
            parts.append(state['note'])
        return '  ·  '.join(parts)

    def _actionable_failure_message(self, exit_code: int) -> str:
        output = self.log.toPlainText()
        lowered = output.lower()
        # uv also writes "No solution found" when the build-backend index
        # request times out. Use the last runtime attempt, not a recovered
        # earlier mirror failure, to distinguish transport from version conflicts.
        runtime_tail=output.rsplit('[运行库] ',1)[-1].lower()
        runtime_timeout=any(word in runtime_tail for word in
            ('operation timed out','connecttimeout','readtimeout','request failed after','连接或传输超时'))
        if self._paused:
            return '任务已取消；已校验文件可复用。下次准备会检查文件并在来源支持时续传。'
        for line in reversed(output.splitlines()):
            # download_models.ps1 could not create the chosen model folder. Before
            # 2026-10-15 a drive root (E:\) ended here and was reported as a
            # runtime failure, which sent the user to the wrong fix.
            if line.startswith('[2BYTEASR_MODEL_ROOT_ERROR] '):
                try:
                    event = json.loads(line.split(' ', 1)[1])
                except (ValueError, TypeError):
                    event = {}
                return tr('模型存储位置不可用：{path}\n{detail}\n请在模型工坊 → 存储管理里换一个可写的文件夹后重试；已下载的模型和设置不受影响。',
                          path=str(event.get('path') or ''), detail=str(event.get('detail') or '')[:220])
        # Structured installer failures take precedence over normal log words
        # such as “Qwen 已存在，纳入校验”. Preserve the first failed stage.
        sources=[]
        failures=[]
        for line in output.splitlines():
            if line.startswith('[2BYTEASR_SOURCE] '):
                try:
                    event=json.loads(line.split(' ',1)[1])
                    if event.get('status')=='trying' and event.get('mode') not in sources:
                        sources.append(event['mode'])
                except (ValueError,TypeError): pass
            if line.startswith(('[2BYTEASR_INSTALL_ERROR] ', '[2BYTEASR_ERROR] ')):
                try:
                    failures.append(json.loads(line.split(' ', 1)[1]))
                except (ValueError, TypeError):
                    continue
        if failures:
                failure=failures[-1]
                # A combination window names the combination, not its first model
                # (2026-10-21: a FireRed load failure was headed "MOSS-…").
                if failure.get('phase') in {'model_loading', 'model_forward', 'inference_verifying'}:
                    header=f"{self.display_name} · 文件已下载并校验，加载或样本试跑时失败\n"
                elif sources:
                    tried=' → '.join(tr(_SOURCE_NAMES.get(mode, mode)) for mode in sources)
                    header=f"{self.display_name} · {tried}（{'已尝试备援' if len(sources)>1 else '未尝试备援'}）\n"
                elif failure.get('phase') in {'tools_preparing', 'interpreter_preparing', 'dependencies_installing'}:
                    header=f"{self.display_name} · 运行环境准备阶段（尚未开始下载权重）\n"
                else:
                    header=f"{self.display_name} · 尚未请求权重源（未尝试备援）\n"
                detail=str(failure.get('message') or failure.get('detail') or '').partition('\n')[0][:220]
                category=failure.get('category','')
                if category in {'','runtime_network'} and runtime_timeout:
                    category='network_timeout'
                if category=='runtime_network':
                    # A conflict, permission or disk problem also makes every source fail.
                    if 'no solution found' in lowered or 'unsatisfiable' in lowered:category='dependency_conflict'
                    elif 'os error 5' in lowered or 'access is denied' in lowered or '拒绝访问' in output:category='permission'
                    elif 'no space left' in lowered or 'disk full' in lowered or 'os error 112' in lowered or '磁盘空间不足' in output:category='disk_space'
                summaries={'permission':'准备目录不可写或文件被占用，请检查日志中的具体路径后重试。',
                    'disk_space':'磁盘空间不足，请为应用数据目录释放空间后重试。',
                    'http_access':'来源拒绝访问（401/403）。请检查该模型的授权要求或选择已验证来源。',
                    'source_unavailable':'锁定版本或文件不存在（404）。请复制诊断反馈，不要反复重下。',
                    'network_timeout':'来源连接或传输停滞超时。请重试或切换已验证来源。',
                    'runtime_network':'运行环境来源暂时不可用。已校验的文件会保留；请稍后重试，并导出部署诊断以确认失败元件。',
                    'connection':'连接中断。已下载分片保留，请检查网络后重试。',
                    'dns':'来源域名无法解析。请检查当前网络并复制诊断。',
                    'proxy':'程序使用的代理无法连接。请检查下载诊断中的代理状态。',
                    'tls_certificate':'TLS 证书验证失败。请检查系统时间与证书；程序不会关闭安全验证。',
                    'rate_limited':'来源暂时限流（429）。请稍后重试。',
                    'invalid_response':'来源返回了错误页或不正确的文件范围；文件没有安装。请切换已验证来源。',
                    'checksum':'文件未通过锁定哈希校验，未标记安装完成。请重试或切换已验证来源。',
                    'hardware_unsupported':'当前硬件无法执行此模型，已校验权重和运行库会保留。',
                    'system_memory':'电脑的可用内存不够加载这个模型（Windows 虚拟内存/页面文件太小），已校验的权重和运行库会保留。'
                        '请先关闭浏览器、游戏等占内存的程序，再点“继续重试”；仍失败时，在“系统属性 → 高级 → 性能设置 → 高级 → 虚拟内存”'
                        '里改为“系统管理的大小”，给系统盘留出至少 10 GB 空闲空间，重启电脑后再试。',
                    'dependency_conflict':'依赖版本冲突，请保留包名与版本日志；更换模型下载源不能解决此问题。'}
                if not category and ('no solution found' in lowered or 'unsatisfiable' in lowered):category='dependency_conflict'
                if (len(sources) > 1 and failure.get('phase') == 'weights_downloading'
                        and category in {'network_timeout', 'connection', 'dns', 'proxy', 'tls_certificate', 'rate_limited'}):
                    # AUTO already tried every source; "switch source" is not advice the user can act on.
                    return header+tr('所有下载来源都没有连通。已下载并校验的部分会保留，稍后点“继续重试”会从断点继续。'
                                     '如果一直失败：导出部署诊断，按失败元件更换来源后重试；无需重装已校验的模型。')+'\n'+detail
                if category in summaries:return header+summaries[category]+'\n'+detail
                stage = {'tools_preparing':'工具准备失败', 'interpreter_preparing':'解释器准备失败', 'dependencies_installing':'依赖安装失败',
                         'weights_downloading':'权重下载或校验失败', 'model_loading':'模型加载失败',
                         'model_forward':'设备/模型前向验证失败', 'inference_verifying':'真实样本推理失败'}.get(failure.get('phase'), '运行库安装失败')
                return header+f"{stage}：{detail}\n已校验的文件会保留。请展开日志查看该阶段的具体错误后重试。"
        if 'no python available to start repair' in lowered:
            return '解释器准备失败：安装器未发现可用于启动修复的 Python。\n这不代表权重损坏；请使用支持私有 Python 自举的安装入口。'
        if "os error 5" in lowered or "拒绝访问" in output or "access is denied" in lowered:
            return (
                "运行库文件无法写入，可能是目录权限不足或文件被占用。\n\n"
                "展开日志查看具体路径，确认该应用数据目录可写后重试。"
            )
        if "no solution found" in lowered or "unsatisfiable" in lowered:
            if runtime_timeout:
                return '运行环境来源连接或传输超时。已校验的文件会保留；请重试或导出部署诊断，确认具体失败元件。'
            return (
                "运行库依赖版本无法兼容，安装尚未完成。\n\n"
                "请保留日志中的包名与版本冲突信息；模型权重下载源不会解决依赖冲突。"
            )
        if '磁盘空间不足' in output or 'no space left' in lowered or 'disk full' in lowered:
            return '磁盘空间不足，准备已停止。请为应用数据目录所在磁盘释放空间后重试。'
        if self._phase in {'preparing', 'runtime_installing', 'tools_preparing', 'interpreter_preparing', 'dependencies_installing'}:
            return f'运行环境准备失败（退出码 {exit_code}）。\n展开日志查看工具、Python 或依赖安装的具体错误；模型下载尚未完成。'
        mode = str(self.source_combo.currentData() or "AUTO")
        host = ""
        for line in reversed(output.splitlines()):
            if line.startswith("[2BYTEASR_SOURCE] "):
                try:
                    payload = json.loads(line.split(" ", 1)[1])
                    host = str(payload.get("host") or "")
                    mode = str(payload.get("mode") or mode)
                except (json.JSONDecodeError, IndexError):
                    pass
                break
        if self._paused:
            category = "cancelled"
        else:
            category = classify_error_text(output)
        error = user_facing_error(
            DownloadSourceError(category, source_mode=mode, host=host, detail=output[-800:])
        )
        return f"{error.message}\n{error.next_action}"

    def _operation_timed_out(self):
        if self.process.state()==QProcess.ProcessState.NotRunning:return
        self._operation_timeout=True
        self._failure_text='模型准备任务已超时；已有文件保留，可重试。'
        self.process.kill()

    def _finished_v2(self, exit_code: int, _status):
        if hasattr(self,'_deadline_timer'):self._deadline_timer.stop()
        if self._operation_timeout:exit_code=124
        self._read_output()
        ok = exit_code == 0 and not self._paused
        if self._journal:
            self._journal.record('cancelled' if self._paused else 'done' if ok else 'failed',
                                 phase=self._phase, exit_code=exit_code, child_pid=self.process.processId())
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if ok else self.progress.value())
        bind_text(self.close_button, '关闭')
        self.pause_button.setVisible(False)
        self._finished_ok = ok
        (bind_text(self.start_button, '完成') if ok else bind_text(self.start_button, '继续重试'))
        self.start_button.setEnabled(True)
        self.start_button.setVisible(True)
        self.source_combo.setEnabled(not ok)
        self.rebuild_runtime_button.setVisible(not self._paused)
        if self._paused:
            message = "任务已暂停。重试时先校验已有文件：模型权重和 PyTorch 安装包从断点继续下载，已完成的依赖直接复用。"
        elif ok:
            message = (
                "✓ 已完成真实加载与样本验证"
                if self._phase == 'ready' else
                "✓ 文件与运行库准备完成 · 使用时验证模型加载"
                if self.model.runtime_available
                else "✓ 权重已校验 · Windows 推理适配不可用"
            )
        else:
            message = self._actionable_failure_message(exit_code)
        self.progress_status.setText(message)
        self.log.appendPlainText(f"\n[{'完成' if ok else '未完成'}] {message}")
        import time
        self._finished_at = time.monotonic()
        self._activity.mark_finished('done' if ok else 'paused' if self._paused else 'failed', self._finished_at)
        self._failure_text = '' if ok or self._paused else message
        self.headline.setText(str(tr('{name} 已准备好', name=self.display_name) if ok else
                                  tr('已暂停：{name}', name=self.display_name) if self._paused else
                                  tr('{name} 没有准备完成', name=self.display_name)))
        self._refresh_view(self._finished_at)
        if not self._paused:
            self._notify_result_sound(ok)
        from .model_state_events import notify,task_transition
        task_transition(self,self.download_keys,self._phase,active=False,operation=getattr(self,'operation','prepare'),outcome='cancelled' if self._paused else 'timeout' if self._operation_timeout else 'success' if ok else 'failure')
        notify(self.download_keys,'cancelled' if self._paused else 'timeout' if self._operation_timeout else 'success' if ok else 'failure')
        self.completed.emit(ok, message)
        if self._resume_with_source:
            # "改用其他来源继续": the stop above was ours; restart with the new source.
            mode, self._resume_with_source = self._resume_with_source, ''
            index = self.source_combo.findData(mode)
            if index >= 0:
                self.source_combo.setCurrentIndex(index)
                QTimer.singleShot(300, self.start)

    def _notify_result_sound(self, ok: bool) -> None:
        if self._result_sound_played:
            return
        self._result_sound_played = True
        _play_download_result_sound(ok)

    def _finished(self, exit_code: int, _status):
        self._read_output()
        ok = exit_code == 0
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if ok else 0)
        (bind_text(self.close_button, '已完成') if ok else bind_text(self.close_button, '关闭'))
        (bind_text(self.start_button, '已完成') if ok else bind_text(self.start_button, '继续重试'))
        self.start_button.setEnabled(not ok)
        self.start_button.setVisible(not ok)
        self.source_combo.setEnabled(not ok)
        message = "模型已经准备好。" if ok else f"下载器退出码：{exit_code}。已完成的分片会保留，可直接重试。"
        self.log.appendPlainText(f"\n[{'完成' if ok else '未完成'}] {message}")
        self.completed.emit(ok, message)

    def _finish_with_error(self, message: str):
        if hasattr(self,'_deadline_timer'):self._deadline_timer.stop()
        from .model_state_events import task_transition
        task_transition(self,self.download_keys,'failed',active=False,operation=getattr(self,'operation','prepare'),outcome='failure')
        self._finished_ok = False
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        bind_text(self.close_button, '关闭')
        bind_text(self.start_button, '继续重试')
        self.start_button.setEnabled(True)
        self.start_button.show()
        self.source_combo.setEnabled(True)
        self.rebuild_runtime_button.setVisible(True)
        self.pause_button.setVisible(False)
        self.log.appendPlainText(f"[错误] {message}")
        import time
        self._finished_at = time.monotonic()
        self._activity.mark_finished('failed', self._finished_at)
        self._failure_text = message
        self.progress_status.setText(message)
        self.headline.setText(str(tr('{name} 没有准备完成', name=self.display_name)))
        self._refresh_view(self._finished_at)
        self._notify_result_sound(False)
        self.completed.emit(False, message)

    def _request_pause(self):
        """Explicit pause requested by the Pause button (does not close window)."""
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._paused = True
            process_id = int(self.process.processId())
            if os.name == "nt" and process_id:
                run_hidden_subprocess(
                    ["taskkill", "/PID", str(process_id), "/T", "/F"],
                    purpose="pause model download process tree",
                    runner=subprocess.run,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                return
            self.process.terminate()
            if not self.process.waitForFinished(2500):
                self.process.kill()
            return

    def _hide_without_stopping(self):
        """Close/hide the dialog without terminating the download process.
        The download task keeps running; the dialog can be reopened later.
        """
        if self.process.state() != QProcess.ProcessState.NotRunning:
            # Keep process alive; just hide the window.
            self.hide()
            return
        self.close()

    def _cancel_or_close(self):
        # Legacy path (e.g., title-bar close). For running tasks, prefer hide.
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._hide_without_stopping()
            return
        self.close()

    def closeEvent(self, event):
        self._diagnostic_cancel.set()
        # P0-7: Closing the details window must NOT stop a running download.
        # The task continues in background. Re-opening the workshop/model page
        # will allow viewing progress by re-showing this dialog instance.
        if self.process.state() != QProcess.ProcessState.NotRunning:
            # Do not kill; just hide the window. Keep process + signals alive.
            self.hide()
            event.accept()
            return
        event.accept()


class ModelTechnicalDialog(QWidget):
    """Compact evidence-first technical panel (content card).

    Intended to be hosted inside MainWindow.ModalHost for no new native HWND.
    When used directly (tests/capture), it can be wrapped by a thin SpringDialog.
    Card is always 100% opaque, shown at final size; only host backdrop fades.
    No geometry animation.
    """

    _ROLE_COPY = {
        "primary": "主力转写：为整段素材建立第一版字幕骨架。",
        "timeline": "字幕时间轴：补足字幕片段、字词的起止时间。",
        "review": "文字复核：用第二路识别结果发现文字和术语差异。",
        "api": "在线识别：作为可配置的云端转写或复核来源。",
    }

    def refresh_theme_palette(self) -> None:
        self.setStyleSheet(build_workshop_qss())

    def __init__(
        self,
        model: WorkshopModel,
        parent=None,
        *,
        role: str | None = None,
        scene: str | None = None,
        api_model: str | None = None,
    ):
        super().__init__(parent)
        self.model = model
        self.reference_role = str(role or model.role)
        self.benchmark_scene = str(
            scene if scene in _BENCHMARK_SCENES else _DEFAULT_BENCHMARK_SCENE
        )
        self.api_model = str(api_model or "")
        self.setObjectName("technicalDetails")
        self.setStyleSheet(build_workshop_qss())
        self.setMinimumSize(0, 0)
        # Detect hosting by MainWindow ModalHost body to avoid assuming QDialog API.
        self._hosted = False
        try:
            p = parent
            while p:
                if hasattr(p, "objectName") and (p.objectName() == "modalCardBody" or hasattr(p, "_modal_host")):
                    self._hosted = True
                    break
                p = p.parentWidget() if hasattr(p, "parentWidget") else None
        except Exception:
            pass
        self._rendered_language = current_language()
        self._build()

    def retranslate_ui(self):
        self.retranslate(current_language())

    def retranslate(self, language: str | None = None):
        """Refresh localized content while preserving the cached panel object."""
        language = language or current_language()
        if language == self._rendered_language:
            return False
        old_panel = getattr(self, "_content_panel", None)
        if old_panel is not None:
            self.layout().removeWidget(old_panel)
            old_panel.hide()
            old_panel.setParent(None)
            old_panel.deleteLater()
        self._rendered_language = language
        self._build()
        return True

    def _build(self):
        outer = self.layout()
        if outer is None:
            outer = QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)

        panel = QFrame()
        panel.setObjectName("technicalDetailsPanel")
        self._content_panel = panel
        outer.addWidget(panel, 1)
        # P0-4: wider padding ~24-28px, use dialog width, no full-column yellow.
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(26, 22, 26, 18)
        layout.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title = QLabel(self.model.name)
        title.setObjectName("technicalDetailsTitle")
        title.setWordWrap(True)
        title_box.addWidget(title)
        language = current_language()
        # Summary right under name (second line), before param cards.
        summary = QLabel(translate(self.model.summary, language))
        summary.setObjectName("technicalDetailsSummary")
        summary.setWordWrap(True)
        title_box.addWidget(summary)
        top.addLayout(title_box, 1)
        # ★ rec + mode in header row (name is always first visual layer)
        if getattr(self.model, "recommended", False):
            rec = PillLabel(
                translate("★ 2ByteASR 推荐", language), "recTag"
            )
            top.addWidget(rec, 0, Qt.AlignmentFlag.AlignTop)
        mode = PillLabel(
            translate("在线 API" if model_is_online(self.model) else "本地模型", language),
            "workshopKindBadge",
        )
        top.addWidget(mode, 0, Qt.AlignmentFlag.AlignTop)
        if not getattr(self, "_hosted", False):
            xbtn = QPushButton("×")
            xbtn.setObjectName("flat")
            xbtn.setFixedSize(28, 28)
            xbtn.clicked.connect(self._close_self)
            top.addWidget(xbtn, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        # Fetch profile early so 4 param cards and later sections use the same data.
        profile = _technical_profile(self.model)
        try:
            if _get_eval_profile is not None:
                extra = _get_eval_profile(self.model.key, current_language())
                if isinstance(extra, dict) and extra:
                    # The external module is the audited source of truth.  A
                    # shallow copy is enough because the panel never mutates
                    # nested metadata.
                    profile.update(extra)
        except Exception:
            pass

        # 4 key param mini-cards immediately after header+summary line.
        # Only light bg on these cards (not whole column yellow). Wider padding ~24-28px at panel level.
        off = profile.get("official") or {}
        def _mini(title, val):
            c = QFrame()
            c.setObjectName("techInfoCard")
            c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            l = QVBoxLayout(c)
            l.setContentsMargins(10, 7, 10, 8)
            l.setSpacing(2)
            t = QLabel(title)
            t.setObjectName("techInfoLabel")
            v = QLabel(str(val) if val else "—")
            v.setObjectName("techInfoValue")
            v.setWordWrap(True)
            v.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            l.addWidget(t)
            l.addWidget(v)
            return c
        info_row = QHBoxLayout()
        info_row.setSpacing(8)
        dev = off.get("developer") or "—"
        prm = off.get("params") or "—"
        langs = off.get("language_summary") or off.get("languages")
        if isinstance(langs, (list, tuple)):
            langs = ", ".join(langs)
        elif not langs:
            langs = "—"
        if profile.get("model_type"):
            mtype = translate(str(profile["model_type"]), language)
        elif model_is_online(self.model):
            mtype = translate("在线 ASR", language)
        elif self.model.key == "moss":
            mtype = translate("ASR · 说话人", language)
        elif self.model.role == "timeline":
            mtype = translate("ASR · 时间轴", language)
        elif self.model.role == "review":
            mtype = translate("ASR · 复核", language)
        else:
            mtype = translate("本地 ASR", language)
        info_row.addWidget(_mini(translate("开发者", language), dev), 1)
        info_row.addWidget(_mini(translate("参数量", language), prm), 1)
        info_row.addWidget(_mini(translate("支持语言", language), langs), 1)
        info_row.addWidget(_mini(translate("模型类型", language), mtype), 1)
        layout.addLayout(info_row)

        rule = QFrame()
        rule.setObjectName("workshopRule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)

        scroll = QScrollArea()
        scroll.setObjectName("technicalDetailsScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("technicalDetailsScrollHost")
        body = QVBoxLayout(host)
        body.setContentsMargins(0, 8, 0, 6)
        body.setSpacing(18)
        scroll.setWidget(host)
        layout.addWidget(scroll, 1)

        # Header and four parameter cards carry the high-signal identity
        # metadata. The scroll body adds non-duplicated official fields and
        # workflow context in a single reading order.
        facts = [
            (translate("架构", language), off.get("architecture")),
            (translate("支持方言", language), off.get("dialects")),
            (tr("音频类型"), off.get("audio_type")),
            (tr("许可协议"), off.get("license")),
            (translate("官方 Runtime", language), off.get("runtime")),
        ]
        self._add_facts_section(
            body,
            translate("基础信息", language),
            [(label, str(value)) for label, value in facts if value],
        )

        responsibility = str(profile.get("responsibility") or self._ROLE_COPY.get(self.model.role, ""))
        self._add_section(
            body,
            translate("在 2ByteASR 中的职责", language),
            responsibility,
        )

        caps = [str(item) for item in (profile.get("capabilities") or []) if str(item).strip()]
        self._add_capability_section(body, translate("核心能力", language), caps)

        language_items = off.get("languages") or []
        if isinstance(language_items, str):
            language_items = [language_items]
        language_lines = [f"{translate(label, language)}: {value}" for label, value in (
            ('语言摘要', off.get('language_summary')),
            ('语言列表', ', '.join(map(str, language_items))),
            ('方言与口音', off.get('dialects')),
            ('代码切换', off.get('code_switching')),
            ('歌唱支持', off.get('singing_support')),
            ('来源', off.get('language_source') or off.get('repo')),
        ) if value]
        if "languages_fully_enumerated" in off:
            language_lines.append(f"{translate('枚举状态', language)}: " + translate(
                "官方已完整枚举" if off["languages_fully_enumerated"] else "官方仅提供摘要或未完整枚举", language))
        self._add_section(
            body,
            translate("支持语言与方言", language),
            "\n".join(language_lines),
        )

        benchmarks = [item for item in (profile.get("benchmarks") or []) if isinstance(item, dict)]
        concrete_benchmarks = [
            item for item in benchmarks
            if self._has_concrete_benchmark_value(str(item.get("value", "")))
        ]
        self._add_benchmark_section(
            body,
            translate("官方 Benchmark", language),
            concrete_benchmarks,
            translate("官方未提供可直接比较的公开数值。", language),
            next(
                (
                    str(item.get("source"))
                    for item in benchmarks
                    if str(item.get("source") or "").strip()
                ),
                "",
            ),
        )

        condition_parts: dict[str, list[str]] = {
            translate("评测口径", language): [],
            translate("硬件", language): [],
            translate("指标方向", language): [],
            translate("资料版本", language): [],
        }
        for benchmark in benchmarks:
            for key, label in (
                ("condition", translate("评测口径", language)),
                ("hardware", translate("硬件", language)),
                ("direction", translate("指标方向", language)),
                ("source_updated", translate("资料版本", language)),
            ):
                value = str(benchmark.get(key, "")).strip()
                if value and value not in condition_parts[label]:
                    condition_parts[label].append(value)
        fallback_condition = str(
            profile.get("condition") or profile.get("test_condition") or ""
        ).strip()
        condition_key = translate("评测口径", language)
        if fallback_condition and fallback_condition not in condition_parts[condition_key]:
            condition_parts[condition_key].append(fallback_condition)
        condition_lines = []
        for label, values in condition_parts.items():
            if values:
                condition_lines.append(f"{label}：{'；'.join(values)}")
        condition_text = "\n".join(condition_lines)
        if not condition_text:
            condition_text = translate("官方未单独提供可核对的测试条件。", language)
        condition_heading = "Benchmark 测试条件"
        self._add_section(body, translate(condition_heading, language), condition_text)

        principles = str(profile.get("principles") or "").strip()
        if principles:
            self._add_section(body, translate("技术原理", language), principles)

        self._add_section(
            body,
            translate("优势", language),
            str(profile.get("strengths") or translate(self.model.description, language)),
        )
        self._add_section(
            body,
            translate("局限", language),
            str(profile.get("limits") or translate("实际效果会受音频质量、语言和硬件配置影响。", language)),
        )
        resources = str(profile.get("resources") or "").strip()
        if resources:
            self._add_section(body, translate("硬件 / Runtime", language), resources)

        for section in profile.get("sections") or []:
            if isinstance(section, dict):
                self._add_section(body, translate(str(section.get("heading") or ""), language),
                                  str(section.get("body") or ""))

        for document in profile.get("license_documents") or []:
            if not isinstance(document, dict) or not document.get("path"):
                continue
            button = QPushButton("↗ " + translate(str(document.get("title") or "许可原文"), language))
            button.setObjectName("workshopSecondary")
            from ..app.license_documents import show_document
            button.clicked.connect(lambda _=False, path=str(document["path"]): show_document(self, path))
            body.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)

        # Keep product recommendation separate from official evidence. Unlike
        # datasets, metrics and hardware are never normalized into a score.
        tw = profile.get("twobyte") or {}
        reason = tw.get("reason") or ""
        accuracy = _metric_evidence(
            self.model, "accuracy", self.reference_role, self.benchmark_scene,
            self.api_model,
        )
        speed = _metric_evidence(
            self.model, "speed", self.reference_role, self.benchmark_scene,
            self.api_model,
        )
        eval_text = (
            translate(str(accuracy.get("caption") or "准确度"), language) + "：" +
            str(accuracy["value"]) + "（" + str(accuracy["note"]) + "）" +
            "\n" + translate("速度", language) + "：" + str(speed["value"]) +
            "（" + str(speed["note"]) + "）" +
            "\n" + translate("推荐理由", language) + "：" +
            str(reason or translate("2ByteASR 工作流选型评价，并非官方统一跑分。", language))
        )
        self._add_section(body, translate("2ByteASR 评价", language), eval_text, tone="evaluation")
        self._add_reference_index_section(body, language)
        self._add_scoring_basis_section(body, language)

        # Official resources stay with the scrollable technical content; only
        # the close command remains fixed at the bottom of the modal.
        def _safe_open(u: str):
            QTimer.singleShot(0, lambda: QDesktopServices.openUrl(QUrl(u)))

        urls = []
        if profile.get("url"):
            urls.append((
                translate("GitHub / 官方仓库", language),
                str(profile.get("url")),
            ))
        if profile.get("hf"):
            urls.append(("Hugging Face", str(profile.get("hf"))))
        if profile.get("modelscope"):
            urls.append(("ModelScope", str(profile.get("modelscope"))))
        if profile.get("paper"):
            urls.append((tr("论文"), str(profile.get("paper"))))
        if profile.get("sources"):
            urls = [(translate(str(item.get("title") or item.get("label") or "官方资料"), language), str(item["url"]))
                    for item in profile["sources"] if isinstance(item, dict) and item.get("url")]

        if urls:
            self._add_links_section(
                body,
                translate("官方资源", language),
                urls,
                _safe_open,
            )
        body.addStretch(1)

        links_row = QHBoxLayout()
        links_row.addStretch(1)
        close = QPushButton(translate("关闭", language))
        close.setObjectName("workshopAction")
        close.clicked.connect(self._close_self)
        links_row.addWidget(close, 0)
        layout.addLayout(links_row)

        # No duplicate parameter grid or "官方信息" section below the header.

    def _close_self(self):
        mw = self._find_main_window()
        if mw and hasattr(mw, "_modal_host") and mw._modal_host.isVisible():
            mw._modal_host._request_close()
        else:
            p = self.parentWidget()
            while p and not isinstance(p, QDialog):
                p = getattr(p, "parentWidget", lambda: None)()
            if p:
                try:
                    p.accept()
                except Exception:
                    p.close()
            else:
                self.hide()

    def _find_main_window(self):
        p = self.parentWidget()
        while p:
            if hasattr(p, "_modal_host"):
                return p
            p = getattr(p, "parentWidget", lambda: None)()
        return None

    def _hosted_in_modal(self):
        return getattr(self, "_hosted", False)

    @staticmethod
    def _has_concrete_benchmark_value(value: str) -> bool:
        value = str(value or "").strip()
        if not value:
            return False
        if re.search(r"\d+(?:\.\d+)?\s*%", value):
            return True
        return bool(
            re.fullmatch(
                r"[<>~=≤≥]?\s*\d+(?:\.\d+)?(?:\s*(?:CER|WER|RTF|x|ms|s))?",
                value,
                flags=re.IGNORECASE,
            )
        )

    @staticmethod
    def _add_capability_section(layout: QVBoxLayout, heading: str, capabilities: list[str]):
        if not capabilities:
            return
        section = QWidget()
        section.setObjectName("technicalSection")
        box = QVBoxLayout(section)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        label = QLabel(heading)
        label.setObjectName("technicalDetailsHeading")
        box.addWidget(label)
        for start in range(0, len(capabilities), 4):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            for capability in capabilities[start : start + 4]:
                row.addWidget(PillLabel(f"{capability} ✓", "technicalCapability"))
            row.addStretch(1)
            box.addLayout(row)
        layout.addWidget(section)

    @staticmethod
    def _add_benchmark_section(
        layout: QVBoxLayout,
        heading: str,
        benchmarks: list[dict],
        empty_text: str,
        source_url: str = "",
    ):
        section = QWidget()
        section.setObjectName("technicalSection")
        box = QVBoxLayout(section)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        label = QLabel(heading)
        label.setObjectName("technicalDetailsHeading")
        box.addWidget(label)

        table = QFrame()
        table.setObjectName("technicalBenchmark")
        table_box = QVBoxLayout(table)
        table_box.setContentsMargins(0, 0, 0, 0)
        table_box.setSpacing(0)

        def _row(values: tuple[str, str, str], header: bool = False):
            host = QWidget()
            if header:
                host.setObjectName("technicalBenchmarkHeader")
            row = QHBoxLayout(host)
            row.setContentsMargins(10, 6, 10, 6)
            row.setSpacing(10)
            for value, stretch in zip(values, (5, 2, 3)):
                cell = QLabel(value)
                cell.setObjectName(
                    "technicalBenchmarkHeaderText" if header else "technicalBenchmarkCell"
                )
                cell.setWordWrap(True)
                cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                if not header:
                    cell.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                row.addWidget(cell, stretch)
            return host

        table_box.addWidget(_row(("数据集", "指标", "数值"), header=True))
        if benchmarks:
            for index, benchmark in enumerate(benchmarks):
                if index:
                    rule = QFrame()
                    rule.setObjectName("workshopRule")
                    rule.setFixedHeight(1)
                    table_box.addWidget(rule)
                table_box.addWidget(
                    _row(
                        (
                            str(benchmark.get("dataset") or "—"),
                            str(benchmark.get("metric") or "—"),
                            str(benchmark.get("value") or "—"),
                        )
                    )
                )
        else:
            empty = QLabel(empty_text)
            empty.setObjectName("technicalBenchmarkCell")
            empty.setWordWrap(True)
            empty.setContentsMargins(10, 8, 10, 9)
            empty.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            table_box.addWidget(empty)
        box.addWidget(table)
        if source_url:
            link = bind_text(QLabel(), '<a href="{source_url}" style="color:#4b7043; text-decoration:none;">查看完整官方 Benchmark ↗</a>', source_url=source_url)
            link.setObjectName("technicalLink")
            link.setOpenExternalLinks(True)
            box.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(section)

    def _add_reference_index_section(self, layout: QVBoxLayout, language: str):
        """第三层：2ByteASR 参考评分及推导（公开换算 / 跨表校准 / 综合估算）。"""
        from twobyteasr.local_models.model_benchmarks import REFERENCE_INDEX_VERSION

        lines = [
            translate(
                "综合直接评测、跨表校准（经共同参照模型）与间接证据档位的 1–100 选型参考；"
                "100 = 当前参考版本与适用场景内的相对领先，不是识别正确率。", language
            ),
            f"{translate('参考版本', language)}: {REFERENCE_INDEX_VERSION}"
            f" · {translate('参照目录固定，不随搜索/筛选/安装态变化', language)}",
        ]
        if self.api_model:
            lines.append(
                f"{translate('当前解析型号', language)}: {self.api_model}"
            )
        for kind, kind_label in (("accuracy", "准确度"), ("speed", "速度")):
            lines.append("")
            kind_caption = kind_label
            if kind == "accuracy" and "ALIGNMENT" in (self.model.asr_capabilities or ()):
                kind_caption = "对齐精度"
            lines.append(f"◆ {translate(kind_caption, language)}")
            found = False
            for scene_key in _BENCHMARK_SCENES:
                evidence = _metric_evidence(
                    self.model, kind, self.reference_role, scene_key, self.api_model
                )
                if evidence is None:
                    continue
                scene_name = _benchmark_scene_label(scene_key, language)
                if evidence.get("available"):
                    found = True
                    lines.append(
                        f"   {scene_name}: {evidence['value']}/100"
                        f"（{translate('依据', language)}: {evidence['note']}）"
                    )
                elif evidence.get("unsupported"):
                    lines.append(f"   {scene_name}: {evidence['note']}")
            gap = translate(_benchmark_reference_gap(self.model.key, kind), language)
            if gap:
                found = True
                lines.append(f"   {translate('缺口', language)}: {gap}")
            if not found:
                lines.append("   " + translate("暂无参考数据", language))
        self._add_section(
            layout,
            translate("2ByteASR 参考评分及推导", language),
            "\n".join(lines),
        )

    def _add_scoring_basis_section(self, layout: QVBoxLayout, language: str):
        """评分依据：基准组、原始指标、公式与来源，全部可追溯。"""
        from twobyteasr.local_models.model_benchmarks import SCORE_FORMULA_VERSION, score_in_group

        groups = _benchmark_groups_for_model(self.model.key)
        lines = [
            translate(
                "卡片分数 = 同组相对指数：round(100 × sqrt(组内最佳 / 当前值))（错误率类），"
                "100 = 该基准组相对最佳，不是识别正确率百分比。",
                language,
            ),
            translate(
                "分数绑定「比较场景 + 基准组 + 参照集合 + 公式版本」，与搜索/筛选/安装状态无关。",
                language,
            ) + f"  {translate('公式', language)} {SCORE_FORMULA_VERSION}",
        ]
        if not groups:
            lines.append(
                translate(
                    "该模型暂无同组可比数据（没有同来源、同协议的公开横评表覆盖它），"
                    "因此不显示分数，避免把占位值伪装成评测结论。",
                    language,
                )
            )
        for group in groups:
            result = score_in_group(group, self.model.key)
            direction = (
                translate("越低越好", language)
                if group.direction == "lower"
                else translate("越高越好", language)
            )
            score_text = (
                f"{result['score']}/100"
                if result is not None and not result["solo"]
                else translate("不显示分数（该表仅此一家来源，无法横比）", language)
            )
            scene_name = _benchmark_scene_label(group.scene, language)
            lines.append("")
            lines.append(
                f"◆ {scene_name} · {translate(group.label, language)}"
            )
            lines.append(
                f"   {translate('原始指标', language)}: {group.metric} "
                f"{group.entries[self.model.key]:g}{group.unit}（{direction}） · "
                f"{translate('评分', language)}: {score_text}"
            )
            lines.append(f"   {translate('评测口径', language)}: {translate(group.protocol, language)}")
            lines.append(
                f"   {translate('来源', language)}: {translate(group.source_name, language)} · "
                f"{_benchmark_source_type_label(group.source_type, language)}"
            )
            lines.append(f"   URL: {group.source_url}")
            lines.append(
                f"   {translate('核实日期', language)}: {group.verified}"
            )
            if group.reference_rows:
                refs = "；".join(
                    f"{translate(row.label, language)} {row.value:g}{group.unit}" for row in group.reference_rows
                )
                lines.append(f"   {translate('同表外部参照', language)}: {refs}")
            if group.notes and group.notes != "solo_source":
                lines.append(f"   {translate('备注', language)}: {translate(group.notes, language)}")
        self._add_section(
            layout,
            translate("评分依据（同组相对分）", language),
            "\n".join(lines),
            tone="evaluation",
        )

    @staticmethod
    def _add_facts_section(
        layout: QVBoxLayout,
        heading: str,
        facts: list[tuple[str, str]],
    ):
        if not facts:
            return
        section = QWidget()
        section.setObjectName("technicalSection")
        box = QVBoxLayout(section)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        label = QLabel(heading)
        label.setObjectName("technicalDetailsHeading")
        box.addWidget(label)

        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for row, (fact_label, fact_value) in enumerate(facts):
            key = QLabel(fact_label)
            key.setObjectName("technicalFactLabel")
            key.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            value = QLabel(fact_value)
            value.setObjectName("technicalFactValue")
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(key, row, 0)
            grid.addWidget(value, row, 1)
        grid.setColumnStretch(1, 1)
        box.addWidget(grid_host)
        layout.addWidget(section)

    @staticmethod
    def _add_links_section(layout, heading, urls, opener):
        section = QWidget()
        section.setObjectName("technicalSection")
        box = QVBoxLayout(section)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        label = QLabel(heading)
        label.setObjectName("technicalDetailsHeading")
        box.addWidget(label)
        for start in range(0, len(urls), 2):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            for text, url in urls[start:start + 2]:
                button = QPushButton(f"↗ {text}")
                button.setObjectName("workshopSecondary")
                button.clicked.connect(lambda _=None, value=url: opener(value))
                row.addWidget(button, 0)
            row.addStretch(1)
            box.addLayout(row)
        layout.addWidget(section)

    @staticmethod
    def _add_section(
        layout: QVBoxLayout,
        heading: str,
        text: str,
        *,
        tone: str = "plain",
    ):
        if not str(heading or "").strip() or not str(text or "").strip():
            return
        section = QFrame() if tone == "evaluation" else QWidget()
        section.setObjectName(
            "technicalEvaluation" if tone == "evaluation" else "technicalSection"
        )
        section_layout = QVBoxLayout(section)
        if tone == "evaluation":
            section_layout.setContentsMargins(12, 10, 12, 11)
        else:
            section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(4)
        label = QLabel(heading)
        label.setObjectName("technicalDetailsHeading")
        section_layout.addWidget(label)
        value = QLabel(text)
        value.setObjectName("technicalDetailsBody")
        value.setWordWrap(True)
        value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        section_layout.addWidget(value)
        layout.addWidget(section)


class _DeferredModelCard(QFrame):
    """Stable row; build the unchanged card only near the viewport."""
    selected = Signal(str)
    action_requested = Signal(str)
    download_requested = Signal(str)
    uninstall_requested = Signal(str)
    api_configure_requested = Signal(str)

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model
        self._card = None
        self._pending = {}
        from ..app.ui_zoom import set_size
        set_size(self,min_h=84)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

    def materialize(self):
        if self._card is None:
            card = self._make_card()
            self._card = card
            for signal in ('selected', 'action_requested', 'download_requested', 'uninstall_requested', 'api_configure_requested'):
                getattr(card, signal).connect(getattr(self, signal).emit)
            if hasattr(self, 'diarize_toggled'):
                card.diarize_toggled.connect(self.diarize_toggled.emit)
                card.far_toggled.connect(self.far_toggled.emit)
            for method, args in self._pending.items():
                getattr(card, method)(*args)
            self.layout().addWidget(card)
            apply_ui_language(card, current_language())
            if isinstance(card,ModelCard):
                from ..app.ui_zoom import apply_to
                apply_to(card)
            card.show()
        return self._card

    def _make_card(self):
        return ModelCard(self.model, self)

    def __getattr__(self, name):
        if name in {'action','download','uninstall','configure','accuracy_bar','speed_bar',
                    'language_badges','title_label','monogram','info_host','metrics_host'}:
            return getattr(self.materialize(), name)
        raise AttributeError(name)

    def _apply(self, method, *args):
        if self._pending.get(method)==args:return
        self._pending[method] = args
        if self._card is not None: getattr(self._card, method)(*args)

    def set_action_state(self, text, enabled): self._apply('set_action_state', text, enabled)
    def set_reference_role(self, *args): self._apply('set_reference_role', *args)
    def sync_configure_button(self, state): self._apply('sync_configure_button', state)
    def set_uninstall_available(self, visible, enabled=True, unknown=False): self._apply('set_uninstall_available', visible, enabled, unknown)
    def set_state_badge(self, text, tone='muted'):
        self._state_badge_state = (text, tone)
        self._apply('set_state_badge', text, tone)
    def set_selected(self, selected):
        self.setProperty('selected', selected)
        self._apply('set_selected', selected)
    def refresh_theme_palette(self):
        if self._card is not None: self._card.refresh_theme_palette()


class _ToolStripPlacer(QObject):
    """Keeps the search and tool buttons beside the tabs while they fit (2026-11-13)."""

    _SEARCH_MIN = 100

    def __init__(self, bar, tabs, below, strip):
        super().__init__(bar)
        self.bar, self.tabs, self.below, self.strip = bar, tabs, below, strip
        self.inline = True
        bar.installEventFilter(self)

    def _needed(self) -> int:
        tabs = [self.tabs.itemAt(i).widget() for i in range(self.tabs.count())]
        tabs = [w for w in tabs if w is not None and w is not self.strip]
        strip = self.strip.layout()
        tools = [strip.itemAt(i).widget() for i in range(1, strip.count())]
        margins = self.tabs.contentsMargins()
        width = margins.left() + margins.right() + sum(w.sizeHint().width() for w in tabs)
        width += self.tabs.spacing() * (len(tabs) + 1)  # between tabs, to the tools, to the stretch
        width += sum(w.sizeHint().width() for w in tools if w is not None) + strip.spacing() * len(tools)
        from ..app.ui_zoom import px
        return width + px(self._SEARCH_MIN, self.bar)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            # 2026-11-27 (user: entering 模型工坊 the parts jump around): the first frame showed the
            # tools beside the tabs and the next one moved them (and every card) down a row. The
            # bar's first size is decided now, before that first frame; later resizes still wait
            # for the end of the layout pass.
            if not self.bar.isVisible() or not getattr(self, '_placed_once', False):
                self._placed_once = self.bar.isVisible()
                self.place()
            QTimer.singleShot(0, self.place)  # outside the layout pass
        return False

    def place(self):
        try:
            inline = self.bar.width() >= self._needed()
        except RuntimeError:  # deleted during teardown
            return
        if inline == self.inline:
            return
        self.inline = inline
        if inline:
            self.below.removeWidget(self.strip)
            self.tabs.insertWidget(self.tabs.count() - 1, self.strip, 1)  # before the trailing stretch
        else:
            self.tabs.removeWidget(self.strip)
            self.below.addWidget(self.strip, 1)


class _DragScroll(QObject):
    """Hold the left button and drag to scroll the model list (2026-11-13).

    The list has no visible scroll bar; the wheel and this drag both scroll
    it. Dragging up moves the content up (shows the models further down).
    A press that does not move past the drag distance stays a normal click;
    once a drag starts, a pressed button is released without clicking.
    Watches the application's mouse events because the press lands on the
    card or button under the cursor, not on the viewport.
    """

    _SKIP = ("QLineEdit", "QAbstractSpinBox", "QComboBox", "QAbstractSlider", "QScrollBar", "QTextEdit",
             "QPlainTextEdit")

    def __init__(self, scroll):
        super().__init__(scroll)
        from PySide6.QtWidgets import QApplication
        self.scroll = scroll
        self._start = None
        self._value = 0
        self._dragging = False
        self._pressed = None
        app = QApplication.instance()
        if app is not None:
            from ..design.app_events import listen, unlisten
            listen(self, (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease))
            scroll.destroyed.connect(lambda *_: unlisten(self))

    def _inside(self, obj) -> bool:
        if not isinstance(obj, QWidget) or not self.scroll.isVisible():
            return False
        viewport = self.scroll.viewport()
        if obj is not viewport and not viewport.isAncestorOf(obj):
            return False
        return not any(obj.inherits(name) for name in self._SKIP)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton and self._inside(obj):
                self._start = event.globalPosition().toPoint()
                self._value = self.scroll.verticalScrollBar().value()
                self._dragging = False
                self._pressed = obj
            return False
        if kind == QEvent.Type.MouseMove and self._start is not None:
            if not event.buttons() & Qt.MouseButton.LeftButton:
                self._start = None
                return False
            from PySide6.QtWidgets import QAbstractButton, QApplication
            delta = event.globalPosition().toPoint().y() - self._start.y()
            if not self._dragging and abs(delta) >= QApplication.startDragDistance():
                self._dragging = True
                self.scroll.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                if isinstance(self._pressed, QAbstractButton):
                    self._pressed.setDown(False)
            if self._dragging:
                self.scroll.verticalScrollBar().setValue(self._value - delta)
                return True
            return False
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton \
                and self._start is not None:
            dragged = self._dragging
            self._start, self._pressed, self._dragging = None, None, False
            if dragged:
                self.scroll.viewport().unsetCursor()
                return True  # the drag is not a click
        return False


class _DeferredPickerCard(_DeferredModelCard):
    """Keep the card wall's state and filters without constructing offscreen cards."""
    diarize_toggled = Signal(bool)
    far_toggled = Signal(bool)

    def __init__(self, model, role, *, parent=None, **options):
        super().__init__(model, parent)
        from .model_picker_copy import picker_copy
        self.role = role
        self._options = options
        self.online = bool(options['online'])
        self.tags = set(picker_copy(model.key, role).tags)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        if options.get('diarization') and role == 'primary':
            self.tags.add('speakers')
        self.setMinimumHeight(240)

    def _make_card(self):
        from .model_picker_cards import PickerCard
        return PickerCard(self.model, self.role, parent=self, **self._options)

    def __getattr__(self, name):
        if name in {'summary_label', 'state_badge', 'diarize', 'far'}:
            return getattr(self.materialize(), name)
        return super().__getattr__(name)

    def set_diarize(self, enabled):
        self._apply('set_diarize', enabled)

    def set_far(self, enabled):
        self._apply('set_far', enabled)

    def matches(self, filter_key):
        from .model_picker_cards import PickerCard
        return PickerCard.matches(self, filter_key)


def _has_downloadable_components() -> bool:
    """Whether the workshop shows 扩展组件 (2026-12-10): one read of the component registry, without
    loading the tab's own module (optional_components_ui); an unreadable registry shows no tab."""
    from . import optional_components
    return bool(optional_components.downloadable())


class _WorkshopTab(QPushButton):
    """Only the active underline moves. Never composite the old list or a floating pet."""

    def __init__(self, text=""):
        super().__init__(text)
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        self.indicator = QVariantAnimation(self)
        self.indicator.setObjectName("workshopRoleIndicator")
        self.indicator.setStartValue(0.)
        self.indicator.setEndValue(1.)
        self.indicator.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.indicator.valueChanged.connect(lambda _: self.update())
        self.toggled.connect(self._toggle)

    def _toggle(self, checked):
        self.indicator.stop()
        if checked and self.isVisible():
            from ..design.ui_motion import motion_duration
            self.indicator.setDuration(motion_duration(160))
            self.indicator.start()

    def hideEvent(self, event):
        self.indicator.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        from ..app.ui_zoom import px
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        line = self.indicator
        fraction = line.currentValue() if line.state() == line.State.Running else 1.
        h = px(3, self)
        painter = QPainter(self)
        painter.fillRect(0, self.height() - h, round(self.width() * fraction), h,
                         QColor(theme_definition(theme_key()).accent))
        painter.end()


@dataclass(frozen=True)
class _RoleView:
    search: str
    chips: frozenset[str]
    sort: str
    detail: str
    scroll: int


class ModelWorkshopPage(QWidget):
    return_requested = Signal()
    terms_requested = Signal()
    history_requested = Signal()
    task_settings_requested = Signal()
    ai_segmentation_requested = Signal()
    update_requested = Signal()
    backend_requested = Signal(str, str)
    api_config_requested = Signal()
    api_preset_requested = Signal(str)
    api_configure_requested = Signal(str)
    models_refreshed = Signal()
    auto_stage_changed = Signal()
    removal_finished = Signal(object)
    removal_planned = Signal(object)
    mac_cpu_runtime_checked = Signal(object)
    registry_checked = Signal(object)
    selection_checked = Signal(object)
    ultra_base_requested = Signal()

    def __init__(self, root: Path, runtime_settings: dict, parent=None, *, defer_ui=False, shell=True):
        super().__init__(parent)
        self._ui_built = False
        self._async_status = defer_ui
        self.root = Path(root)
        self.runtime_settings = runtime_settings
        self._installed: set[str] = set()
        # 2026-10-12: one refresh per real change. _state_memo holds each
        # (model, role) state for the duration of one refresh pass; the
        # signature lets entries skip a refresh whose inputs are unchanged.
        self._state_memo: dict | None = None
        self._last_refresh_signature = None
        self._refresh_count = 0
        self._registry = None
        self._selection_pending = {}
        self._selection_failures = {}
        self._selection_serial = 0
        self.selection_checked.connect(self._selection_check_done)
        from .model_state_events import bus
        bus().changed.connect(self._state_changed)
        self._registry_check_running = False
        self._registry_check_failed = False
        self._shown_once = False
        self._staged_registry = None
        self._recheck_keys: set[str] = set()   # just downloaded or removed: unknown until checked again
        self.registry_checked.connect(self._registry_check_done)
        self._cards: dict[str, ModelCard] = {}
        self._removing: set[str] = set()
        self.removal_finished.connect(self._removal_finished)
        self.removal_planned.connect(self._confirm_model_removal)
        self._download_dialogs: list[ModelDownloadDialog] = []
        self._technical_cache: dict[str, ModelTechnicalDialog] = {}
        self._density_comfortable = None
        self._filter_signature = None
        self._mac_cpu_probe_running = False
        self._mac_cpu_probe_result = None
        self.mac_cpu_runtime_checked.connect(self._mac_cpu_runtime_checked)
        self.browser_role = "primary"
        self.detail_model_key = "moss"
        self.api_target_role = "primary"
        stored = QSettings("2ByteASR", "ModelWorkshop")
        self._sort_mode = str(stored.value("sort_mode", "recommended"))
        if self._sort_mode not in {"recommended", "size"}:
            self._sort_mode = "recommended"
        # 比较场景绑定评分口径：切换场景 = 切换基准组，不改变排序与筛选。
        self._benchmark_scene = str(stored.value("benchmark_scene", _DEFAULT_BENCHMARK_SCENE))
        if self._benchmark_scene not in _BENCHMARK_SCENES:
            self._benchmark_scene = _DEFAULT_BENCHMARK_SCENE
        self._filter_chips = set(stored.value("filter_chips", []) or [])
        self._role_views = {}
        self._first_view = _RoleView("", frozenset(self._filter_chips), self._sort_mode, "", 0)
        self.setObjectName("modelWorkshopRoot")
        from ..app.ui_zoom import set_sheet
        set_sheet(self, build_workshop_qss())
        if defer_ui:
            if shell:                      # without it the caller goes on to ensure_ui() at once
                self._build_shell()
        else:
            self._build()
            self._ui_built = True
        self._download_activity_timer = QTimer(self)
        self._download_activity_timer.setInterval(500)
        self._download_activity_timer.timeout.connect(self._sync_download_activity)
        if self._async_status:
            self._check_registry_in_background()
            self.refresh(check_status=False)
        else:
            self.refresh()

        # P1-9: safe orphan temp cleanup. The scan can traverse a large runtime
        # evidence tree, so both startup and periodic work stay off the GUI thread.
        self._temp_cleanup_lock = threading.Lock()
        self._temp_cleanup_running = False
        self._temp_cleanup_timer = QTimer(self)
        self._temp_cleanup_timer.setInterval(60_000)
        self._temp_cleanup_timer.timeout.connect(self._periodic_temp_cleanup)
        QTimer.singleShot(0, self._periodic_temp_cleanup)

    def ensure_ui(self):
        if self._ui_built and not self.__dict__.get('_ui_refresh_pending', False):
            return
        if not self._ui_built:
            self._build()
            self._ui_built = True
        self._ui_refresh_pending = False
        self.refresh(registry=self._registry, check_status=False)
        if self._density_comfortable is not None:
            density, self._density_comfortable = self._density_comfortable, None
            self.apply_density(density)

    def prepare_hidden_steps(self):
        """Build the page, its cards and their polish while it is hidden (2026-11-18).

        The first visit used to build the UI, three cards and their styles
        before its first frame (300-470 ms). Home's idle preparation runs
        these steps; each ``yield`` gives the event loop a turn. Once the page
        is shown the normal visit paths take over and the steps stop.
        """
        if self.isVisible():
            return
        if not self._ui_built:
            self._build()
            self._ui_built = True
            self._ui_refresh_pending = True
            yield
        if self.isVisible():
            return
        if self.__dict__.get('_ui_refresh_pending', False):
            self.ensure_ui()
            yield
        # The remaining cards stay deferred: built hidden, their layouts were
        # flushed by any later full-window layout pass (Studio's hub entry
        # paid 130 ms for 24 cards). They still build behind the veil on show.
        from ..design.gui_slices import GuiSlice
        from shiboken6 import isValid
        budget = GuiSlice(12)
        for widget in reversed(self.findChildren(QWidget)):
            if self.isVisible() or not isValid(self):
                return
            if isValid(widget):
                widget.ensurePolished()
            if budget.due():
                yield
                budget.resume()
        self.ensurePolished()

    def settle_hidden_page(self) -> None:
        """The list's final geometry while the page is still hidden (idle preparation, 2026-12-21).

        The list is not laid out on a hidden page (see ``card_layout.setEnabled`` in
        ``_build_content``), so the first visit laid all rows out in front of the user. Done once
        here, at the size the page will have; a visit then finds rows, columns and wrapped texts
        where they stay."""
        for _ in self.settle_hidden_steps():
            pass

    def settle_hidden_steps(self):
        """``settle_hidden_page``, one pass over the list a turn (all of them took 110 ms at once)."""
        layout = getattr(self, 'card_layout', None)
        if layout is None or self.isVisible() or self.width() < 2 or self.height() < 2:
            return
        layout.setEnabled(True)
        layout.invalidate()
        corner = QRect(0, 0, 1, 1)
        placed = None
        try:
            self._sync_list_columns()
            for _ in range(6):
                # Qt lays out a whole hidden page only to draw it: one pixel of it is drawn.
                self.grab(corner)
                yield
                if self.isVisible():
                    return                 # opened meanwhile: its own showing lays it out
                self._settle_rows(every=True)
                rows = [card.geometry() for card in self._cards.values() if not card.isHidden()]
                if rows == placed:
                    break
                placed = rows
                yield
                if self.isVisible():
                    return
        finally:
            if not self.isVisible():
                layout.setEnabled(False)
        self._hidden_page_size = self.size()
        self._hidden_cards_changed = False

    def _settle_rows(self, *, every: bool = False) -> None:
        """Apply the width a row got while it was hidden (names, columns) and pass its new height
        on to the list. ``every`` row does the latter on a hidden page, where a layout tells its
        parent only when it is activated, from the inside out."""
        from shiboken6 import isValid
        for wrapper in self._cards.values():
            card = wrapper if isinstance(wrapper, ModelCard) else wrapper.__dict__.get('_card')
            if card is None or wrapper.isHidden() or not isValid(card):
                continue
            late = getattr(card, '_resize_pending', False)
            if late:
                card._resize_pending = False
                card._apply_resize()
            if late or every:
                for part in (card._text_host, card.info_host, card, wrapper):
                    part.layout().activate()

    def settle_first_frame(self) -> None:
        """Nothing moves after the page's picture is taken (2026-12-21).

        User: the workshop looks different when entered and when loaded - positions and sizes.
        The rows' widths, the column widths and the header were finished by queued passes, one
        event-loop turn after ``PageHold`` had taken the picture that slides in. They run here;
        a page that did not change while it was hidden has nothing to do."""
        if not self._ui_built or not self.isVisible():
            return
        if getattr(self, '_column_sync_pending', False):
            self._sync_list_columns()
        self._settle_rows()
        from ..design.ui_motion import flush_layout_requests
        flush_layout_requests()

    def refresh_theme_palette(self) -> None:
        from ..app.ui_zoom import set_sheet
        set_sheet(self, build_workshop_qss())
        if self._ui_built:
            self._refresh_detail_logo()
        self._queue_column_sync()

    def _mac_cpu_runtime_checked(self, result):
        self._mac_cpu_probe_running = False
        self._mac_cpu_probe_result = result
        self.refresh()

    def _periodic_temp_cleanup(self):
        """P1-9: periodic safe orphan cleanup. Never touches active/resumable."""
        # Hidden model maintenance must not scan the recording/evidence tree
        # while Studio is playing. Downloads have their own completion cleanup.
        if not self.isVisible():
            return
        active: set[str] = set()
        for dialog in list(self._download_dialogs):
            try:
                if dialog.process.state() != QProcess.ProcessState.NotRunning:
                    active.update(str(key) for key in (dialog.download_keys or ()) if key)
            except Exception:
                pass
        with self._temp_cleanup_lock:
            if self._temp_cleanup_running:
                return
            self._temp_cleanup_running = True

        def work() -> None:
            try:
                cleanup_orphan_download_temps(self.root, active)
            except Exception:
                pass
            finally:
                with self._temp_cleanup_lock:
                    self._temp_cleanup_running = False

        threading.Thread(
            target=work,
            daemon=True,
            name="model-workshop-temp-cleanup",
        ).start()

    def _build_shell(self):
        from ..design.ui_navigation import WorkspaceSidebar
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        self._loading_sidebar = WorkspaceSidebar("workshop", object_name="workshopSidebar")
        nav = self._loading_sidebar.navigation
        nav.recognition_requested.connect(self.return_requested)
        nav.terms_requested.connect(self.terms_requested)
        nav.history_requested.connect(self.history_requested)
        # The same cards as the built sidebar (a copy until it is built): nothing on the left moves.
        from .bundle_summary import BundleSummaryPanel
        self._loading_sidebar.body.addWidget(BundleSummaryPanel(), 1)
        outer.addWidget(self._loading_sidebar)
        self._loading_content = QFrame()
        self._loading_content.setObjectName("workshopContent")
        layout = QVBoxLayout(self._loading_content)
        layout.setContentsMargins(16, 12, 16, 12)
        title = bind_text(QLabel(), '模型工坊')
        title.setObjectName("workshopPageTitle")
        style_workspace_page_title(title)
        layout.addWidget(title)
        status = bind_text(QLabel(), '正在准备模型列表…')
        status.setObjectName("workshopMuted")
        layout.addWidget(status)
        layout.addStretch(1)
        outer.addWidget(self._loading_content, 1)

    def _build(self):
        outer = self.layout()
        if outer is None:
            outer = QHBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(12)
        else:
            for placeholder in (self._loading_sidebar, self._loading_content):
                outer.removeWidget(placeholder)
                placeholder.hide()
                placeholder.deleteLater()
            self._loading_sidebar = self._loading_content = None
        outer.addWidget(self._build_sidebar())
        # P0: use QSplitter for content + detail so model clicks NEVER change the right panel width.
        # Width stability is owned by the splitter layout, not by content sizeHint or detail children.
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(4)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_content())
        detail_scroll = QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail_scroll.setMinimumWidth(360)
        detail_scroll.setMaximumWidth(400)
        detail_scroll.setWidget(self._build_detail())
        split.addWidget(detail_scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        # Initial sizes give list room and lock detail ~360px; user resize of splitter is allowed but model switch won't push.
        split.setSizes([620, 360])
        outer.addWidget(split, 1)
        self._responsive_split = split
        self._responsive_detail = detail_scroll

    def resizeEvent(self, event):
        super().resizeEvent(event)
        split = getattr(self, '_responsive_split', None)
        if split is None:
            return
        # The table needs a readable name column beside its fixed language,
        # score and action columns. Open details on demand on laptop widths.
        compact_detail = self.width() < 1520
        self._detail_is_compact = compact_detail
        split.setOrientation(Qt.Orientation.Horizontal)
        from ..app.ui_zoom import set_size
        set_size(self._responsive_detail,min_w=0 if compact_detail else 300,max_w=16777215 if compact_detail else 400)
        # Qt drops a closed panel's handle only once the page shows: a page prepared while hidden
        # was 4 px narrower and wrapped its texts again on the first visit (2026-12-21).
        split.setHandleWidth(0 if compact_detail else 4)
        if not getattr(self, '_model_tools_hidden', False):  # 扩展组件 shown: optional_components_ui restores them
            if self._responsive_detail.parentWidget() is split:
                self._responsive_detail.setVisible(not compact_detail)
            self.compact_details_button.setVisible(compact_detail)
        self.role_subtitle.setVisible(self.height() >= 480)

    def apply_ui_zoom(self,factor):
        self._queue_column_sync()
        self._refresh_detail_logo()

    def _refresh_detail_logo(self):
        if hasattr(self,'detail_monogram'):
            model=next((m for m in MODELS if m.key==self.detail_model_key),None)
            if model is not None:
                self.detail_monogram.setPixmap(model_tile_pixmap(
                    model, self.detail_monogram.width(), self.devicePixelRatioF()))

    def _queue_column_sync(self):
        # Native style repolishing can restore old fixed widths after the
        # zoom traversal. Finish the shared table geometry after that pass.
        if getattr(self, '_column_sync_pending', False):
            return
        self._column_sync_pending = True
        QTimer.singleShot(0, self._sync_list_columns)

    def _sync_list_columns(self):
        from shiboken6 import isValid
        if not isValid(self):
            return
        self._column_sync_pending = False
        header = getattr(self, 'list_header', None)
        if header is None:
            return
        from ..app.ui_zoom import effective_factor
        header.apply_ui_zoom(effective_factor(self))
        for wrapper in getattr(self, '_cards', {}).values():
            card = wrapper.__dict__.get('_card')
            if card is not None and isValid(card):
                card._sync_column_sizes()

    def _show_compact_details(self):
        if self._responsive_detail.parentWidget() is not self._responsive_split:
            self._responsive_detail.window().show()
            return
        from ..design.main_ui_dialogs import SpringDialog, DialogSurface
        dialog=SpringDialog(self)
        dialog.setWindowTitle(self.detail_title.text())
        dialog.resize(min(600,self.width()),min(640,self.height()))
        layout=QVBoxLayout(dialog);layout.setContentsMargins(0,0,0,0)
        surface=DialogSurface(dialog,title=self.detail_title.text(),close_callback=dialog.reject)
        layout.addWidget(surface)
        surface.body_layout.setContentsMargins(0,0,0,0)
        surface.body_layout.addWidget(self._responsive_detail)
        self._responsive_detail.show()
        close=QPushButton('关闭');close.clicked.connect(dialog.reject)
        surface.footer_layout.addStretch();surface.footer_layout.addWidget(close)
        def restore(_result):
            self._responsive_split.addWidget(self._responsive_detail)
            self._responsive_detail.setVisible(not getattr(self, '_detail_is_compact', True))
            dialog.deleteLater()
        dialog.finished.connect(restore)
        dialog.show()
        self._compact_detail_dialog=dialog

    def _build_sidebar(self) -> QFrame:
        # 2026-10-12: the shared sidebar column (same fixed width, heading and
        # navigation as Recognition History and Term Library); the workshop's
        # own sections below word-wrap inside it.
        from ..design.ui_navigation import WorkspaceSidebar

        sidebar = WorkspaceSidebar("workshop", object_name="workshopSidebar")
        self.sidebar = sidebar
        layout = sidebar.body

        self.workspace_navigation = sidebar.navigation
        self.workspace_navigation.recognition_requested.connect(self.return_requested)
        self.workspace_navigation.terms_requested.connect(self.terms_requested)
        self.workspace_navigation.history_requested.connect(self.history_requested)
        self.nav_group = self.workspace_navigation.group
        self.workshop_nav_button = self.workspace_navigation.buttons["workshop"]

        # 2026-11-23 (user): the term library and the history show the same cards (copies of this
        # one, ``bundle_summary``), so the left column stays the same on all three pages.
        from .bundle_summary import BundleSummaryPanel
        panel = BundleSummaryPanel(source=True)
        self.bundle_panel = panel
        self.combo_title = panel.combo_title
        self.combo_model_labels = panel.combo_model_labels
        self.combo_status_labels = panel.combo_status_labels
        self.download_estimate = panel.download_estimate
        self.health_summary = panel.health_summary
        self.health_bar = panel.health_bar
        self.storage_button = panel.storage_button
        panel.storage_requested.connect(self._show_storage_manager)
        layout.addWidget(panel, 1)
        return sidebar

    def restore_active_navigation(self):
        if not self._ui_built and getattr(self, '_loading_sidebar', None) is None:
            return                         # no stand-in: the page is built with this entry chosen
        nav = self.workspace_navigation if self._ui_built else self._loading_sidebar.navigation
        nav.set_active("workshop")

    def focus_primary_backend(self, backend: str):
        self.ensure_ui()
        """Open the primary tab on the model chosen by the setup wizard."""
        key = {
            "moss": "moss",
            "firered": "firered",
            "qwen_local": "qwen_local",
            "whisper_turbo": "whisper",
            "sensevoice": "sensevoice",
            "paraformer": "paraformer",
            "funasr_nano": "funasr_nano",
            "glm_asr_nano": "glm_asr_nano",
            "api": next((m.key for m in MODELS if
                         self.runtime_settings.get("models", {}).get("qwen_asr_api_provider", "qwen31_filetrans")
                         in api_presets_of(m)),
                        "custom_asr_api"),
        }.get(str(backend))
        self._set_role("api" if backend == "api" else "primary")
        if key in self._cards:
            self._view_model(key)

    def _build_content(self) -> QFrame:
        content = QFrame()
        content.setObjectName("workshopContent")
        content.setMinimumWidth(0)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setContentsMargins(16,0,16,0)
        title_box = QVBoxLayout()
        title = QLabel("模型工坊")
        title.setObjectName("workshopPageTitle")
        style_workspace_page_title(title)
        self.page_title = title
        title_box.addWidget(title)
        self.role_subtitle = QLabel("按角色组合识别能力；每个角色都可替换、关闭或改用在线 API。")
        subtitle = self.role_subtitle
        subtitle.setObjectName("workshopMuted")
        subtitle.setWordWrap(True)
        title_box.addWidget(subtitle)
        top.addLayout(title_box, 1)
        self.available_badge = QLabel()
        self.available_badge.setObjectName("workshopBadge")
        self.available_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.available_badge, 0, Qt.AlignmentFlag.AlignTop)
        self.compact_details_button=QPushButton('模型详情')
        self.compact_details_button.clicked.connect(self._show_compact_details)
        self.compact_details_button.hide()
        top.addWidget(self.compact_details_button,0,Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        self.download_activity = QFrame()
        self.download_activity.setObjectName("workshopDownloadActivity")
        activity_layout = QHBoxLayout(self.download_activity)
        activity_layout.setContentsMargins(10, 7, 8, 7)
        activity_layout.setSpacing(9)
        activity_icon = QLabel()
        activity_icon.setPixmap(
            _icon("fa5s.download", _active_accent_text()).pixmap(18, 18)
        )
        activity_layout.addWidget(activity_icon)
        self.download_activity_text = QLabel("模型正在后台下载")
        self.download_activity_text.setObjectName("workshopDownloadActivityText")
        self.download_activity_text.setMinimumWidth(150)
        activity_layout.addWidget(self.download_activity_text)
        self.download_activity_progress = QProgressBar()
        self.download_activity_progress.setObjectName(
            "workshopDownloadActivityProgress"
        )
        self.download_activity_progress.setTextVisible(False)
        self.download_activity_progress.setRange(0, 100)
        self.download_activity_progress.setValue(0)
        activity_layout.addWidget(self.download_activity_progress, 1)
        self.download_activity_button = QPushButton("查看下载")
        self.download_activity_button.setObjectName("workshopSecondary")
        self.download_activity_button.clicked.connect(
            lambda _checked=False: self._show_active_download()
        )
        activity_layout.addWidget(self.download_activity_button)
        self.download_activity.hide()
        layout.addWidget(self.download_activity)

        # 2026-11-12 (workshop design A): underlined tabs with a count, on a rule.
        tab_bar = QFrame()
        tab_bar.setObjectName("workshopTabBar")
        tabs = QHBoxLayout(tab_bar)
        tabs.setContentsMargins(16, 0, 16, 0)
        tabs.setSpacing(22)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_counts: dict[str, QLabel] = {}
        for text, role in (("主力转写", "primary"), ("字幕时间轴", "timeline"), ("文字复核", "review"), ("在线 API", "api")):
            button = _WorkshopTab(text)
            button.setObjectName("workshopTab")
            button.setCheckable(True)
            button.setProperty("role", role)
            button.setChecked(role == self.browser_role)
            button.clicked.connect(lambda _checked=False, value=role: self._set_role(value))
            inner = QHBoxLayout(button)
            inner.setContentsMargins(0, 0, 0, 3)
            inner.addStretch(1)
            count = QLabel(str(sum(1 for model in MODELS
                                   if model_platform_available(model) and role in _browser_groups(model))))
            count.setObjectName("workshopTabCount")
            count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            inner.addWidget(count, 0, Qt.AlignmentFlag.AlignVCenter)
            self.tab_counts[role] = count
            self.tab_group.addButton(button)
            tabs.addWidget(button)
        # 2026-12-10: optional downloadable components get a tab after 在线 API, only while one of
        # them can be downloaded. Its page (optional_components_ui, loaded on the first click) takes
        # the model list's place; browser_role keeps one of the four roles above.
        if _has_downloadable_components():
            self.components_tab = bind_text(_WorkshopTab(), "扩展组件")
            self.components_tab.setObjectName("workshopTab")
            self.components_tab.setCheckable(True)
            self.components_tab.setSizePolicy(QSizePolicy.Policy.Fixed,
                                              self.components_tab.sizePolicy().verticalPolicy())
            self.components_tab.setStyleSheet('padding-right: 2px;')  # no count badge to make room for
            self.components_tab.clicked.connect(self._show_optional_components)
            tabs.addWidget(self.components_tab)
        layout.addWidget(tab_bar)

        self.ai_segmentation_button = QPushButton("AI 模型 / 智能断句")
        self.ai_segmentation_button.setObjectName("workshopToolButton")
        install_themed_icon(self.ai_segmentation_button, "fa5s.project-diagram")
        self.ai_segmentation_button.clicked.connect(self.ai_segmentation_requested)
        self.task_settings_button = QPushButton("高级设置 / 任务设置")
        self.task_settings_button.setObjectName("workshopToolButton")
        install_themed_icon(self.task_settings_button, "fa5s.sliders-h")
        self.task_settings_button.clicked.connect(self.task_settings_requested)

        # 2026-11-13: search and tools share the tab row (was a second row).
        self.search = QLineEdit()
        self.search.setObjectName("workshopSearch")
        bind_text(self.search, '搜索模型或使用场景', property='placeholderText')
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(100)
        self.search.textChanged.connect(self._apply_filter)
        self.sort_filter_button = QPushButton("排序与筛选")
        self.sort_filter_button.setObjectName("workshopToolButton")
        install_themed_icon(self.sort_filter_button, "fa5s.filter")
        self.sort_filter_button.clicked.connect(self._toggle_sort_filter)
        self.tool_strip = QWidget()
        self.tool_strip.setObjectName("workshopToolStrip")
        # No minimum of its own: the placer moves it below the tabs before it
        # would be squeezed, so it never widens the page.
        self.tool_strip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tools = QHBoxLayout(self.tool_strip)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(8)  # closer than the tabs' 22px
        tools.addWidget(self.search, 1, Qt.AlignmentFlag.AlignVCenter)
        for tool in (self.ai_segmentation_button, self.task_settings_button, self.sort_filter_button):
            tools.addWidget(tool, 0, Qt.AlignmentFlag.AlignVCenter)
        tabs.setSpacing(18)  # tighter so the tools fit beside the tabs; wider than label-to-count (8)
        for button in self.tab_group.buttons():
            button.setSizePolicy(QSizePolicy.Policy.Fixed, button.sizePolicy().verticalPolicy())
        tabs.addWidget(self.tool_strip, 1)
        tabs.addStretch(0)  # keeps the tabs left when the tools move below
        # Too narrow for tabs and tools on one line (small window, high zoom):
        # the tools drop to their own row under the tabs.
        self._tool_row_below = QHBoxLayout()
        self._tool_row_below.setContentsMargins(16, 0, 16, 0)
        layout.addLayout(self._tool_row_below)
        self._tool_placer = _ToolStripPlacer(tab_bar, tabs, self._tool_row_below, self.tool_strip)
        self.sort_filter_popover = QFrame(self)
        self.sort_filter_popover.setObjectName("workshopSortPopover")
        self.sort_filter_popover.setWindowFlags(Qt.WindowType.Popup)
        self.sort_filter_popover.hide()
        pop = QVBoxLayout(self.sort_filter_popover)
        pop.setContentsMargins(12, 10, 12, 12)
        pop.addWidget(QLabel("排序"))
        self._sort_group = QButtonGroup(self.sort_filter_popover)
        for key, label in (
            ("recommended", "推荐"),
            ("size", "体积"),
        ):
            radio = QRadioButton(label)
            radio.setProperty("sort", key)
            radio.setChecked(key == self._sort_mode)
            self._sort_group.addButton(radio)
            radio.toggled.connect(self._sort_changed)
            pop.addWidget(radio)
        # 比较场景：决定卡片相对分使用哪个基准组（入口收进排序与筛选弹层，
        # 不新增工具栏；切换不影响排序/筛选/安装状态）。
        pop.addWidget(QLabel("比较场景"))
        self._scene_group = QButtonGroup(self.sort_filter_popover)
        self._scene_group.setExclusive(True)
        for key, (label_zh, _label_en) in _BENCHMARK_SCENES.items():
            radio = QRadioButton(label_zh)
            radio.setProperty("scene", key)
            radio.setChecked(key == self._benchmark_scene)
            bind_text(radio, '相对评分的比较口径；无该场景同组数据的模型会如实显示“暂无同组数据”', property='toolTip')
            self._scene_group.addButton(radio)
            radio.toggled.connect(self._scene_changed)
            pop.addWidget(radio)
        pop.addWidget(QLabel("筛选"))
        self._filter_buttons: dict[str, QPushButton] = {}
        # "all" clears other filters → show everything for this role.
        all_chip = QPushButton("全部")
        all_chip.setCheckable(True)
        all_chip.setChecked(len(self._filter_chips) == 0)
        all_chip.clicked.connect(lambda: self._set_chips(set()))
        self._filter_buttons["__all__"] = all_chip
        pop.addWidget(all_chip)
        for key, label in (
            ("local", "本地"),
            ("online", "在线"),
            ("installed", "已安装"),
            ("not_installed", "未安装"),
        ):
            chip = QPushButton(label)
            chip.setCheckable(True)
            chip.setChecked(key in self._filter_chips)
            chip.toggled.connect(self._filters_changed)
            self._filter_buttons[key] = chip
            pop.addWidget(chip)

        scroll = QScrollArea()
        scroll.setObjectName("workshopScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 2026-11-13: no visible scroll bar; the wheel or a left-button drag scrolls.
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._drag_scroll = _DragScroll(scroll)
        host = QWidget()
        host.setObjectName("workshopScrollHost")
        self.card_layout = QVBoxLayout(host)
        self.card_layout.setContentsMargins(0, 0, 0, 0)
        self.card_layout.setSpacing(8)
        self.list_header = self._build_list_header()
        self.card_layout.addWidget(self.list_header)
        by_key = {model.key: model for model in MODELS}
        for key in CANONICAL_MODEL_ORDER:
            model = by_key.get(key)
            if model is None:
                continue
            card = (_DeferredModelCard if self._async_status else ModelCard)(model, host)
            card.selected.connect(self._select_model)
            card.action_requested.connect(self._perform_action)
            card.download_requested.connect(self._download_card)
            card.uninstall_requested.connect(self._uninstall_model)
            card.api_configure_requested.connect(self.api_configure_requested.emit)
            self._cards[model.key] = card
            self.card_layout.addWidget(card)
        self.empty_label = QLabel("没有符合当前筛选的模型。")
        self.empty_label.setObjectName("workshopMuted")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setMinimumHeight(100)
        self.card_layout.addWidget(self.empty_label)
        self.card_layout.addStretch(1)
        # Laid out only while the page shows (see showEvent): a grab or render
        # anywhere in the app flushes every posted layout request, hidden pages
        # included, and the card list was 0.2-0.3 s of opening a project in the
        # workbench (2026-11-19).
        self.card_layout.setEnabled(self.isVisible())
        scroll.setWidget(host)
        if self._async_status:
            self._card_viewport = _CardViewport(scroll, self._cards, workshop=self)
        layout.addWidget(scroll, 1)
        return content

    def _show_optional_components(self):
        from .optional_components_ui import show_in_workshop
        show_in_workshop(self)

    def _build_list_header(self) -> QWidget:
        return model_list_header()

    def _build_detail(self) -> QFrame:
        detail = QFrame()
        detail.setObjectName("workshopDetail")
        # P0 Resize: allow detail to participate in horizontal expansion but keep a sane max
        # so middle list gets the majority of new space.
        self.detail = detail
        # P0: width is owned by the outer splitter / workshop layout.
        # Never mutate geometry from content. Title and body only wrap.
        # P0: lock detail width so model switch never changes panel width (content wraps only).
        detail.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        detail.setMinimumWidth(0)
        detail.setMaximumWidth(380)
        layout = QVBoxLayout(detail)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        # 2026-11-11 (workshop design A): logo + name + badges, description,
        # two metric cards, languages, workflow, one facts card, then actions.
        head = QHBoxLayout()
        head.setSpacing(12)
        self.detail_monogram = QLabel()
        self.detail_monogram.setObjectName("workshopMonogram")
        self.detail_monogram.setFixedSize(52, 52)
        self.detail_monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.detail_monogram, 0, Qt.AlignmentFlag.AlignTop)
        head_text = QVBoxLayout()
        head_text.setSpacing(5)
        self.detail_title = QLabel()
        self.detail_title.setObjectName("workshopDetailTitle")
        self.detail_title.setWordWrap(True)
        # Explicitly prevent the title from affecting panel width.
        self.detail_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head_text.addWidget(self.detail_title)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.detail_rec_note = PillLabel("★ 2ByteASR 推荐", "recTag")
        self.detail_rec_note.setVisible(False)
        chips.addWidget(self.detail_rec_note)
        self.detail_badge = PillLabel("", "workshopStateBadge")
        chips.addWidget(self.detail_badge)
        chips.addStretch(1)
        head_text.addLayout(chips)
        head.addLayout(head_text, 1)
        layout.addLayout(head)
        self.detail_description = QLabel()
        self.detail_description.setObjectName("workshopMuted")
        self.detail_description.setWordWrap(True)
        self.detail_description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.detail_description)
        self.detail_rec_reason = QLabel()
        self.detail_rec_reason.setObjectName("workshopRecommendationReason")
        self.detail_rec_reason.setVisible(False)
        self.detail_rec_reason.setWordWrap(True)
        self.detail_rec_reason.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.detail_rec_reason)
        self.detail_metric_section = QLabel("2ByteASR 参考指数")
        self.detail_metric_section.setObjectName("workshopDetailCaption")
        self.detail_metric_section.setToolTip(COMPARISON_NOTE)
        layout.addWidget(self.detail_metric_section)
        metric_cards = QHBoxLayout()
        metric_cards.setSpacing(10)
        self.capability_rows: list[RatingBar] = []
        for label in ("转写准确度", "速度指数"):
            frame = QFrame()
            frame.setObjectName("workshopMetricCard")
            frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            frame_box = QVBoxLayout(frame)
            frame_box.setContentsMargins(12, 10, 12, 10)
            bar = RatingBar(
                label,
                {"available": False, "value": "—", "note": "读取官方资料"},
                label_width=0, card=True,
            )
            bar.setProperty("metricKind", "accuracy" if label == "转写准确度" else "speed")
            frame_box.addWidget(bar)
            metric_cards.addWidget(frame, 1)
            self.capability_rows.append(bar)
        layout.addLayout(metric_cards)
        language_title = QLabel("支持语言")
        language_title.setObjectName("workshopDetailCaption")
        layout.addWidget(language_title)
        from .model_language_badges import LanguageBadgeRow
        self.detail_languages = LanguageBadgeRow(grid_columns=3, fill=True)
        layout.addWidget(self.detail_languages)
        workflow_title = QLabel("工作方式")
        workflow_title.setObjectName("workshopDetailCaption")
        layout.addWidget(workflow_title)
        # One line of steps (音频 → 语音识别 → 文本 + 时间轴); the longer
        # notes stay in the tooltip and the technical details.
        self.detail_workflow = QLabel(detail)
        self.detail_workflow.setObjectName("workshopDetailBody")
        self.detail_workflow.hide()
        self.detail_workflow_host = QWidget()
        self.detail_workflow_flow = _PillFlowLayout(self.detail_workflow_host, spacing=3)
        layout.addWidget(self.detail_workflow_host)
        facts = QFrame()
        facts.setObjectName("workshopFactCard")
        facts_grid = QGridLayout(facts)
        facts_grid.setContentsMargins(14, 12, 14, 12)
        facts_grid.setHorizontalSpacing(14)
        facts_grid.setVerticalSpacing(7)

        def fact_row(row, key):
            caption = QLabel()
            bind_text(caption, key)
            caption.setObjectName("workshopFactKey")
            facts_grid.addWidget(caption, row, 0, Qt.AlignmentFlag.AlignTop)
            value = QLabel()
            value.setObjectName("workshopFactStrong")
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            facts_grid.addWidget(value, row, 1)
            return value

        self.detail_task = fact_row(0, "用途")
        self.detail_run = fact_row(1, "运行")
        self.install_size_card = fact_row(2, "磁盘")
        self.install_size_card.setToolTip(SIZE_NOTE)
        self.detail_source = fact_row(3, "来源")
        facts_grid.setColumnStretch(1, 1)
        facts_box = QVBoxLayout()
        facts_grid.addLayout(facts_box, 4, 0, 1, 2)
        self.detail_install = QLabel()
        self.detail_install.setObjectName("workshopMuted")
        self.detail_install.setWordWrap(True)
        self.detail_install.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        facts_box.addWidget(self.detail_install)
        layout.addWidget(facts)
        self.detail_haas_options = QFrame()
        options = QGridLayout(self.detail_haas_options)
        options.setContentsMargins(0, 0, 0, 0)
        self.detail_haas_precision = QComboBox()
        self.detail_haas_precision.setObjectName('haasPrecision')
        for label, value in (('Q8_0（推荐）', 'q8_0'), ('F16（高精度）', 'f16'), ('Q4_K（低资源）', 'q4_k')):
            self.detail_haas_precision.addItem(tr(label), value)
        self.detail_haas_device = QComboBox()
        self.detail_haas_device.setObjectName('haasDevice')
        self.detail_haas_device.addItem('CPU', 'cpu')
        self.detail_haas_device.addItem('NVIDIA CUDA', 'cuda')
        for row, label, selector in ((0, '模型精度', self.detail_haas_precision),
                                     (1, '执行设备', self.detail_haas_device)):
            options.addWidget(QLabel(tr(label)), row, 0)
            options.addWidget(selector, row, 1)
            selector.activated.connect(self._change_haas_configuration)
        self.detail_haas_speakers = QCheckBox(tr('本机独立区分说话人'))
        self.detail_haas_speakers.clicked.connect(self._change_haas_configuration)
        options.addWidget(self.detail_haas_speakers, 2, 0, 1, 2)
        self.detail_haas_disk = QLabel()
        self.detail_haas_disk.setWordWrap(True)
        options.addWidget(self.detail_haas_disk, 3, 0, 1, 2)
        self.detail_haas_import = QPushButton(tr('导入本机 GGUF'))
        self.detail_haas_import.setObjectName('workshopToolButton')
        self.detail_haas_import.clicked.connect(self._import_haas)
        options.addWidget(self.detail_haas_import, 4, 0, 1, 2)
        self.detail_haas_options.hide()
        layout.addWidget(self.detail_haas_options)
        # 文案保持紧凑，主要操作稳定落在详情栏底部。
        layout.addStretch(1)
        layout.addSpacing(16)
        self.detail_action = QPushButton()
        self.detail_action.setObjectName("workshopPrimary")
        self.detail_action.setMinimumHeight(42)
        self.detail_action.clicked.connect(lambda: self._perform_action(self.detail_model_key))
        layout.addWidget(self.detail_action)
        self.detail_docs = QPushButton("技术说明")
        self.detail_docs.setObjectName("workshopToolButton")
        self.detail_docs.clicked.connect(self._show_technical_details)
        # API 模型详情：显式配置入口（三十四轮——配置完成后没有再次编辑
        # key/模型/地址的办法）。
        self.detail_configure = QPushButton("配置密钥与接口")
        self.detail_configure.setObjectName("workshopSecondary")
        install_themed_icon(self.detail_configure, "fa5s.key")
        self.detail_configure.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detail_configure.clicked.connect(self._configure_current_api)
        layout.addWidget(self.detail_configure)
        self.detail_configure.hide()
        manage_row = QHBoxLayout()
        manage_row.setSpacing(8)
        manage_row.addWidget(self.detail_docs, 1)
        self.detail_repair = QPushButton("校验修复")
        self.detail_repair.setObjectName("workshopToolButton")
        self.detail_repair.clicked.connect(self._repair_selected)
        manage_row.addWidget(self.detail_repair, 1)
        self.detail_uninstall = QPushButton("删除文件")
        bind_text(self.detail_uninstall, "永久删除模型文件", property="toolTip")
        self.detail_uninstall.setObjectName("workshopDangerText")
        self.detail_uninstall.clicked.connect(self._uninstall_selected)
        manage_row.addWidget(self.detail_uninstall, 1)
        layout.addLayout(manage_row)
        note = QLabel("模型切换只影响下一次字幕任务")
        note.setObjectName("workshopTiny")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(note)
        return detail

    def apply_density(self, comfortable: bool):
        """Responsive typography only. Do NOT force fixed widths that break free resize (P0)."""
        from ..design.typography import TITLE_FONT_STACK
        from ..design.tokens import WEIGHT_SCALE
        comfortable = bool(comfortable)
        if self._density_comfortable is comfortable:
            return
        self._density_comfortable = comfortable
        if not self._ui_built:
            return
        # Sidebar/detail widths are now set via SizePolicy + max in _build_*; keep only font scaling here.
        # 2026-11-26 (user): the page title in 猫啃什锦黑 like the side column (ui_navigation.PAGE_TITLE_QSS).
        from ..design.typography import PLAYFUL_FONT_STACK
        self.page_title.setStyleSheet(
            emphasis_qss(f"font-family: {PLAYFUL_FONT_STACK}; "
            f"font-size: {26 if comfortable else 23}px; font-weight: {WEIGHT_SCALE['heavy']};")
        )
        self.detail_title.setStyleSheet(
            emphasis_qss(f"font-family: {TITLE_FONT_STACK}; "
            f"font-size: {21 if comfortable else 19}px; font-weight: {WEIGHT_SCALE['heavy']};")
        )
        for card in self._cards.values():
            card.setMinimumHeight(84)

    def update_runtime_settings(self, runtime_settings: dict):
        self.runtime_settings = runtime_settings
        # Entering the page or returning home used to rebuild every card's
        # state (a second refresh right after construction). Refresh only
        # when something it shows can differ; downloads, removals, storage
        # changes and language switches call refresh() themselves.
        if self._refresh_signature() != self._last_refresh_signature:
            self.refresh(registry=self._registry, check_status=False)

    def _refresh_signature(self) -> tuple:
        from ..system.environment import preflight_cache_token
        from ..providers.llm_config import secrets_path
        from ..runtime_paths import user_data_root

        def stamp(path: Path):
            try:
                stat = path.stat()
                return stat.st_mtime_ns, stat.st_size
            except OSError:
                return None
        try:
            models = json.dumps(self.runtime_settings.get("models", {}), sort_keys=True, default=str)
        except (TypeError, ValueError):
            models = repr(self.runtime_settings.get("models", {}))
        downloads = []
        for dialog in self._download_dialogs:
            try:
                if dialog.process.state() != QProcess.ProcessState.NotRunning:
                    downloads.extend(str(key) for key in (dialog.download_keys or ()))
            except RuntimeError:
                continue
        from ..recognition.recognition_choices import spoken_language
        models += "|" + spoken_language(self.runtime_settings)  # Japanese/English change the timeline cards
        return (models, current_language(), stamp(secrets_path()),
                stamp(user_data_root() / 'model-readiness'), preflight_cache_token(),
                _registry_fingerprint(self._registry), tuple(sorted(downloads)),
                tuple(sorted(self._removing)), id(self._mac_cpu_probe_result))

    def background_busy(self) -> bool:
        return self._registry_check_running

    def _reading_files(self) -> bool:
        """The model files are being read and no finished check is known yet (first run): counts
        and 「未安装」 would only be what was read so far (2026-12-21)."""
        registry = self._registry
        if registry is None:
            return self._async_status and not self._registry_check_failed
        return bool(getattr(registry, 'pending_keys', ()))

    def _holds_last_state(self, registry) -> bool:
        """A check still running adds nothing to a finished one that is already on the page.

        2026-12-21 (user: entering the workshop changes a lot of numbers a moment later): every
        check starts with 'no model read yet', so a visit counted 已安装 6 -> 0 -> 1 -> 4 -> 6 and
        blanked every badge. The last finished state stays until the new one is complete."""
        known = self._registry
        return (bool(getattr(registry, 'pending_keys', ())) and known is not None
                and not getattr(known, 'pending_keys', ()) and not getattr(known, 'error', ''))

    def page_settled(self) -> bool:
        """The page and its model list are built (the main window shows a page only then:
        ``design.transitions.PageHold``). A status check still running only updates badges."""
        if not self._ui_built:
            return False
        viewport = getattr(self, '_card_viewport', None)
        return not getattr(viewport, 'building', False)

    def showEvent(self, event):
        layout = getattr(self, 'card_layout', None)
        if layout is not None and not layout.isEnabled():
            layout.setEnabled(True)
            if self.size() != getattr(self, '_hidden_page_size', None) or getattr(self, '_hidden_cards_changed', False):
                layout.invalidate()
                layout.activate()
            self._hidden_cards_changed = False
        self._present_last_known()
        for wrapper in self._cards.values() if self._ui_built else ():
            card = wrapper if isinstance(wrapper, ModelCard) else wrapper.__dict__.get('_card')
            if isinstance(card, ModelCard):
                card.release_uninstall_room()
        # The home picker shares this controller, but the model it just used
        # may be filtered out of the workshop's last category.
        if self._ui_built and self._cards[self.detail_model_key].isHidden():
            first = next((m.key for m in self._ordered_models() if not self._cards[m.key].isHidden()), None)
            if first:
                self._view_model(first)
        super().showEvent(event)
        self._download_activity_timer.start()
        self._temp_cleanup_timer.start()
        if self._shown_once:
            # Files may have changed outside the app since the last visit:
            # re-check the registry off the GUI thread; refresh only on change.
            QTimer.singleShot(0, self, self._check_after_entry_motion)
        self._shown_once = True

    def _present_last_known(self):
        """A check that finished while the page was hidden is shown with its first frame, not
        after the page has arrived (2026-12-21)."""
        if not (self._async_status and self._ui_built and self._shown_once):
            return
        if self._staged_registry is not None:
            self._present_staged_registry(self._staged_registry)
            return
        from .model_status_cache import cached_registry
        registry = cached_registry(self.root)
        if registry is not None and registry is not self._registry and not getattr(registry, 'pending_keys', ()):
            self._present_registry(registry)

    def _check_after_entry_motion(self):
        if self.isVisible():
            def check():
                self._present_staged_registry(self._staged_registry)
                self._check_registry_in_background()

            after_motion = getattr(self.window(), '_after_page_motion', None)
            if callable(after_motion):
                after_motion(self, check)
            else:
                check()

    def hideEvent(self, event):
        for name in ('_download_activity_timer','_temp_cleanup_timer'):
            timer = getattr(self,name,None)
            if timer is not None: timer.stop()
        super().hideEvent(event)
        layout = getattr(self, 'card_layout', None)
        if layout is not None and not self.isVisible():
            self._hidden_page_size = self.size()
            layout.setEnabled(False)

    def _check_registry_in_background(self, *, force=False):
        if self._registry_check_running:
            if force and self._async_status:
                from .model_status_cache import request_registry
                request_registry(self.root, self.registry_checked.emit, force=True,
                                 progress_callback=self.registry_checked.emit)
            return
        self._registry_check_running = True
        self._registry_check_failed = False
        if self._async_status:
            from .model_status_cache import request_registry
            request_registry(self.root, self.registry_checked.emit, force=force,
                             progress_callback=self.registry_checked.emit)
            return
        root = Path(self.root)
        signal = self.registry_checked

        def work():
            try:
                from .model_registry import scan_model_registry
                registry = scan_model_registry(install_root=root)
            except Exception:  # noqa: BLE001 - the visible state stays as it was
                registry = None
            try:
                signal.emit(registry)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="workshop-registry-check").start()

    def _registry_check_done(self, registry):
        if self._async_status and registry is not None:
            from .model_status_cache import registry_is_current
            if not registry_is_current(self.root, registry):
                return  # invalidated after emit but before this queued GUI callback
        self._registry_check_running = bool(getattr(registry,'pending_keys',()))
        after_motion = getattr(self.window(), '_after_page_motion', None)
        if self._async_status and self._shown_once and callable(after_motion):
            ticket = self._staged_registry = (registry,)
            if self.isVisible():
                after_motion(self, lambda: self._present_staged_registry(ticket))
            return
        self._present_registry(registry)

    def _present_staged_registry(self, ticket):
        if ticket is None or ticket is not self._staged_registry:
            return
        self._staged_registry = None
        registry, = ticket
        from .model_status_cache import registry_is_current
        if registry is None or registry_is_current(self.root, registry):
            self._present_registry(registry)

    def _present_registry(self, registry):
        if registry is None:
            self._registry_check_failed = True
            self._recheck_keys.clear()
            self.refresh(registry=self._registry, check_status=False)
            return
        if self._holds_last_state(registry):
            return
        answered = bool(self._recheck_keys) and not getattr(registry, 'pending_keys', ())
        if answered:
            self._recheck_keys.clear()
        if answered or _registry_fingerprint(registry) != _registry_fingerprint(self._registry):
            self.refresh(registry=registry)

    def _realize_first_cards(self):
        viewport = getattr(self, '_card_viewport', None)
        if viewport is not None:
            viewport.schedule()
            return
        if self._async_status and not self.isVisible():
            return  # the viewport's Show schedules bounded creation after shell paint
        for card in [card for card in self._cards.values() if not card.isHidden()]:
            if isinstance(card, _DeferredModelCard): card.materialize()
        viewport = getattr(self, '_card_viewport', None)
        if viewport is not None: viewport.schedule()

    def _active_download_dialog(
        self, download_key: str | None = None
    ) -> ModelDownloadDialog | None:
        for dialog in reversed(self._download_dialogs):
            try:
                running = (
                    dialog.process.state() != QProcess.ProcessState.NotRunning
                )
            except RuntimeError:
                continue
            if not running:
                continue
            if download_key is None or download_key in dialog.download_keys:
                return dialog
        return None

    def _show_active_download(self, download_key: str | None = None):
        dialog = self._active_download_dialog(download_key)
        if dialog is None:
            dialog = self._active_download_dialog()
        if dialog is None:
            self._sync_download_activity()
            return
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def _sync_download_activity(self):
        if not self._ui_built or not self.isVisible():
            return
        dialog = self._active_download_dialog()
        if dialog is None:
            self.download_activity.hide()
            return

        self.download_activity.show()
        activity = getattr(dialog, '_activity', None)
        if (activity is not None and getattr(dialog, '_started_at', 0.0)
                and dialog.process.state() != QProcess.ProcessState.NotRunning):
            # 2026-10-21: the step, measured percent and health of the hidden
            # window. Without a measured figure the bar shows completed steps
            # instead of a busy animation.
            fraction = activity.task_fraction()
            if fraction is None and dialog.progress.maximum() > dialog.progress.minimum():
                fraction = dialog.progress.value() / dialog.progress.maximum()
            if fraction is None:
                index, count = activity.step_position()
                fraction = (index - 1) / count
            self.download_activity_progress.setRange(0, 100)
            self.download_activity_progress.setValue(int(round(100 * fraction)))
            self.download_activity_text.setText(f"{dialog.display_name} · {dialog.background_summary()}")
            return
        minimum = dialog.progress.minimum()
        maximum = dialog.progress.maximum()
        if maximum <= minimum:
            self.download_activity_progress.setRange(0, 0)
            percent_text = ""
        else:
            value = max(minimum, min(dialog.progress.value(), maximum))
            self.download_activity_progress.setRange(minimum, maximum)
            self.download_activity_progress.setValue(value)
            percent_text = f" · {value}%"
        status = dialog.progress_status.text().splitlines()[0].strip()
        if len(status) > 44:
            status = status[:43] + "…"
        label = dialog.display_name
        if status:
            label += f" · {status}"
        self.download_activity_text.setText(label + percent_text)

    def refresh(self, registry=None, *, check_status=True):
        if not self.isVisible():
            self._hidden_cards_changed = True
        if self._async_status:
            if registry is None:
                from .model_status_cache import cached_registry
                registry = cached_registry(self.root)
                if self._holds_last_state(registry):
                    registry = self._registry
                if check_status:
                    self._check_registry_in_background(force=True)
            self._registry = registry
            self._installed = registry.installed_keys() if registry is not None else set()
            if not self._ui_built:
                self._last_refresh_signature = self._refresh_signature()
                self.models_refreshed.emit()
                return
        self._refresh_count += 1
        self._state_memo = {}
        try:
            self._refresh(registry)
        finally:
            self._state_memo = None
        self._publish_bundle()
        self._last_refresh_signature = self._refresh_signature()
        self.models_refreshed.emit()

    def _publish_bundle(self):
        """The term library's and the history's sidebar copies show what this sidebar shows."""
        panel = self.__dict__.get('bundle_panel')
        if panel is not None:
            panel.publish()

    def _refresh(self, registry=None):
        language = current_language()
        self._refresh_role_subtitle()
        if registry is None and not self._async_status:
            from .model_registry import scan_model_registry
            registry = scan_model_registry(install_root=Path(self.root))
        self._registry = registry
        self._installed = self._registry.installed_keys() if self._registry is not None else set()
        reading = self._reading_files()
        available = 'models available' if language == 'en' else ui_literal('个模型可用', language)
        self._keep_badge_room(f'88 {available}')
        bind_text(self.available_badge, tr('正在检查…') if reading else f'{self._available_count()} {available}')
        local_models = tuple(model for model in MODELS if model.install_keys)
        installed_count = sum(
            1
            for model in local_models
            if all(key in self._installed for key in model.install_keys)
        )
        self.set_health(0 if reading else installed_count, len(local_models))
        if self._registry is None or reading:
            self.health_summary.setText(tr('模型检查失败，重新打开模型列表可重试。' if self._registry_check_failed else '正在检查模型文件…'))
        if self._registry is not None and self._registry.error:
            self.health_summary.setText(self._registry.error)
            self.health_summary.setWordWrap(True)
        self._refresh_combo()
        self._refresh_role_cards()

    def _keep_badge_room(self, widest: str) -> None:
        """「N 个模型可用」 is as wide while its number is not known yet, and with two digits.
        The caller sets the badge's text after this."""
        badge = self.available_badge
        badge.ensurePolished()
        measured = widest, badge.font().key()
        if getattr(self, '_badge_room', None) != measured:
            self._badge_room = measured
            badge.setText(widest)
            badge.setMinimumWidth(badge.sizeHint().width())

    def _refresh_role_cards(self, *, navigation=False):
        language = current_language()
        reading = self._reading_files()
        for key, card in self._cards.items():
            model = card.model
            if navigation and self.browser_role not in _browser_groups(model):
                continue
            state = self._model_state(model, self.browser_role)
            text, enabled = self._action_text(model, state)
            card.set_action_state(text, enabled)
            card.sync_configure_button(state)
            card.set_selected(state == "selected")
            manageable = self._has_managed_local_files(model)
            card.set_uninstall_available(manageable, not self._model_is_current(model) and key not in self._removing,
                                         unknown=reading and bool(model.download_key))
            if model.api_preset:
                ready = state in {"configured", "selected"}
                card.set_state_badge(
                    translate(
                        "已配置" if ready else "未配置",
                        language,
                    ),
                    "ready" if ready else "missing",
                )
            else:
                ready = state in {"selected", "installed", "language_unused"}
                badge_text = (
                    "下载中"
                    if state == "downloading"
                    else ("当前使用" if state=="selected" else "已就绪" if ready else "未安装")
                )
                if state=='checking':badge_text='检查中'
                if state=='check_failed':badge_text='模型检查失败'
                if state=='runtime_missing':badge_text='权重已安装 · 环境未就绪'
                if state=='inference_pending':badge_text='文件完整 · 待验证'
                if state=='load_failed':badge_text='验证未通过'
                if state=='selection_failed':badge_text='状态检查超时'
                if state=='unsupported_role':badge_text='此用途不支持'
                if state=='experiment_unready':badge_text='基础可用 · 实验精修待验证'
                if ready and model.key=='qwen_aligner':
                    from ..recognition.qwen_family import route_note
                    note=route_note(self.runtime_settings)
                    if note:
                        brief=('用于日语、英语等' if 'FireRed' in note else '用于英语等回退' if 'MFA' in note else note)
                        badge_text += ' · '+brief
                if state=='partial':badge_text='权重不完整'
                if state=='unreadable':badge_text='目录无法读取'
                if state=='platform_unverified':badge_text='当前平台未验证'
                if state=='platform_unavailable' and (model.platforms or model.download_key in MAC_GPU_DOWNLOAD_KEYS):
                    badge_text='仅限 Apple Silicon Mac'
                if state=='downloading':
                    dialog=self._active_download_dialog(model.download_key)
                    badge_text=('正在验证' if getattr(dialog,'operation','prepare')=='verify' else
                                '正在配置环境' if getattr(dialog,'_phase','') in {'runtime_installing','environment','dependencies_installing','interpreter_preparing'} else '正在准备文件')
                card.set_state_badge(
                    translate(badge_text, language),
                    "ready"
                    if ready
                    else ("muted" if state == "downloading" else "missing"),
                )
        self._apply_filter()
        if not self.detail.isHidden():
            self._refresh_detail()
        self._realize_first_cards()


    def _model_is_current(self, model: WorkshopModel) -> bool:
        return model.key in self._current_model_keys()

    def _download_card(self, key: str):
        model = next((m for m in MODELS if m.key == key), None)
        if model is not None:
            self._view_model(key)
            self._download(model)



    def set_health(self, installed_count: int, total_count: int):
        missing = max(0, int(total_count) - int(installed_count))
        if hasattr(self, "health_bar"):
            self.health_bar.setRange(0, max(1, int(total_count)))
            self.health_bar.setValue(max(0, int(installed_count)))
        (bind_text(self.health_summary, f'Installed {installed_count} · Not installed {missing}') if current_language() == 'en' else bind_text(self.health_summary, '已安装 {value0} · 未安装 {value1}', value0=installed_count, value1=missing))
        self._publish_bundle()

    def _current_model_keys(self) -> set[str]:
        models = self.runtime_settings.get("models", {})
        current: set[str] = set()
        selected = {
            "primary": str(models.get("primary_asr_backend", "moss")),
            "timeline": str(models.get("firered_asr_backend", "local")),
            "review": str(models.get("qwen_asr_backend", "api")),
        }
        for model in MODELS:
            if not model.download_key:
                continue
            bindings = dict(model.adapter_bindings)
            if any(bindings.get(role) == backend for role, backend in selected.items()):
                current.add(model.key)
                current.update(model.install_keys)
        return current

    def _show_storage_manager(self):
        dialog = ModelStorageDialog(
            self.root,
            MODELS,
            self._current_model_keys,
            lambda key, name: self.download_combination([key], name),
            self._uninstall_model,
            self,
        )
        dialog.exec()
        self.refresh()

    def _available_count(self) -> int:
        return sum(
            self._model_state(self._cards[model.key].model) in {"installed", "selected", "configured"}
            for model in MODELS
            if model.available and model.runtime_available
        )

    def _has_managed_local_files(self, model: WorkshopModel) -> bool:
        model = self._active_haas_variant(model)
        if not model.download_key:return False
        record=self._registry.record(model.download_key) if self._registry else None
        return bool(model.download_key in self._installed or
                    (record and record.installation_path.exists()))

    def _model_state(self, model: WorkshopModel, role: str | None = None) -> str:
        role = role or self.browser_role
        memo = self._state_memo
        if memo is not None:
            key = (model.key, role)
            if key not in memo:
                memo[key] = _spoken_timeline_state(self.runtime_settings, model, role,
                                                   self._compute_model_state(model, role))
            return memo[key]
        return _spoken_timeline_state(self.runtime_settings, model, role, self._compute_model_state(model, role))

    def _compute_model_state(self, model: WorkshopModel, role: str) -> str:
        model = self._active_haas_variant(model)
        if role == "timeline" and not _local_timeline_supported(model):
            return "unsupported_role"
        models = self.runtime_settings.get("models", {})
        if model.key == 'haas_ja' and role == 'timeline' and models.get('primary_asr_backend') != 'haas_ja':
            return 'unsupported_role'
        if model.key in {'qwen_aligner','mfa_aligner'}:
            if role != 'timeline':return 'unsupported_role'
            if not model_platform_available(model):return 'platform_unavailable'
            if model.key in self._selection_pending:return 'checking'
            if model.key in self._selection_failures:return 'selection_failed'
            if model.download_key and self._active_download_dialog(model.download_key):return 'downloading'
            if not self._recheck_keys.isdisjoint(model.install_keys):return 'checking'
            registry=getattr(self,'_registry',None)
            snapshots=getattr(registry,'alignment_readiness',None)
            if snapshots is None:
                if self._async_status:return 'checking'
                from .alignment_readiness import inspect
                snapshots=inspect(registry) if registry else {}
                if registry is not None:registry.alignment_readiness=snapshots
            from .alignment_readiness import effective_snapshot
            snapshot=effective_snapshot(registry,model.key,self.runtime_settings)
            state=snapshot.get('state','checking')
            if state!='installed':return state
            from ..recognition.qwen_family import canonical_backend,head_requested
            selected=canonical_backend(models.get('firered_asr_backend','local'))==model.key
            return 'selected' if selected else 'installed'
        if not model_platform_available(model):
            return 'platform_unavailable'
        mac_gpu = sys.platform == 'darwin' and model.download_key in MAC_GPU_DOWNLOAD_KEYS
        if mac_gpu and _host_platform_tag() != 'darwin-arm64':
            return 'platform_unavailable'
        if (sys.platform == 'darwin' and model.download_key and model.download_key != 'sensevoice'
                and not model.platforms and not mac_gpu):
            return 'platform_unavailable'
        if not model.available:
            return "planned"
        if model.download_key and self._active_download_dialog(model.download_key):
            return "downloading"
        registry = getattr(self, '_registry', None)
        if self._async_status and registry is None and model.install_keys:
            return 'check_failed' if self._registry_check_failed else 'checking'
        if registry is not None and any(key in getattr(registry,'pending_keys',()) for key in model.install_keys):
            return 'checking'
        if self._async_status and not self._recheck_keys.isdisjoint(model.install_keys):
            return 'checking'
        if registry and registry.error and model.install_keys:
            return 'unreadable'
        records = [registry.record(key) for key in model.install_keys] if registry else []
        if any(record and record.health.value == 'UNREADABLE' for record in records):
            return 'unreadable'
        if any(record and record.health.value in {'PARTIAL', 'CORRUPT'} for record in records):
            return 'partial'
        if model.api_preset:
            from ..providers.llm_config import read_asr_api_key
            from ..app.ui import ASR_API_PRESETS
            card_preset = card_api_preset(model, models)
            # The saved address belongs to the saved provider; another channel
            # of the same card is looked up at its own preset address.
            card_url = (str(models.get("qwen_asr_api_url", "") or "")
                        if card_preset == models.get("qwen_asr_api_provider") or len(api_presets_of(model)) == 1
                        else str((ASR_API_PRESETS.get(card_preset) or {}).get("url") or ""))
            configured = bool(read_asr_api_key(card_preset, card_url)[0])
            if model.api_preset=='spark_asr_v2':
                from ..providers.llm_config import read_spark_credentials
                from ..providers.spark_asr import URL
                configured=all(read_spark_credentials(URL).values())
            if role == "primary":
                role_backend = models.get("primary_asr_backend")
            elif role in {"api", "review"}:
                # 「在线 API」浏览/详情视角：主力或复核任一角色在用即视为
                # 当前使用（此前只查复核后端，详情面板永不显示选中态）。
                role_backend = (
                    "api"
                    if "api" in {
                        models.get("primary_asr_backend"),
                        models.get("qwen_asr_backend"),
                    }
                    else models.get("qwen_asr_backend")
                )
            else:
                role_backend = models.get("qwen_asr_backend")
            active = (
                role_backend == "api"
                and models.get("qwen_asr_api_provider", "qwen31_filetrans") in api_presets_of(model)
            )
            if active and configured:
                return "selected"
            if configured:
                return "configured"
            return "configure"
        installed = bool(model.install_keys) and all(key in self._installed for key in model.install_keys)
        if not installed:
            return "missing"
        if model.key == "mfa_aligner":
            # Its own conda runtime (scripts/install_mfa_runtime.py), 2026-10-19.
            from ..recognition.mfa_aligner import runtime_python as mfa_runtime_python
            if not mfa_runtime_python():
                return 'runtime_missing'
        elif model.key == 'haas_ja':
            from .haas_preparation import readiness
            from ..recognition.haas_backend import configuration
            state = readiness(configuration(self.runtime_settings))
            if state != 'installed':
                return state
        elif model.key in {'cohere_transcribe', 'cohere_transcribe_nano'}:
            # Its own Python 3.12 / Transformers 5 runtime (2026-12-08).
            from ..recognition.cohere_backend import runtime_python as cohere_runtime_python
            if not cohere_runtime_python():
                return 'runtime_missing'
        elif model.platforms:
            # MLX models run in their own torch-free runtime (2026-10-13).
            from ..recognition.mlx_backend import runtime_python as mlx_runtime_python
            if not mlx_runtime_python():
                return 'runtime_missing'
        if mac_gpu:
            # Registered only after the readiness check ran on this Mac (prepare_local).
            from ..system.runtime_registry import resolve_runtime_python
            roles = ('main', 'moss') if model.download_key == 'moss' else ('main',)
            if not all(resolve_runtime_python(name, register=False) for name in roles):
                return 'runtime_missing'
        if sys.platform == 'darwin' and model.download_key == 'sensevoice':
            from ..system.environment import fast_preflight
            runtime_check = fast_preflight('main')
            if runtime_check is None:
                runtime_check = self._mac_cpu_probe_result
                if runtime_check is None and not self._mac_cpu_probe_running:
                    self._mac_cpu_probe_running = True
                    def probe_cpu():
                        from ..system.environment import preflight, PreflightResult
                        try:
                            result = preflight('main')
                        except Exception as exc:
                            result = PreflightResult(role='main', ok=False, problems=[str(exc)])
                        try:
                            self.mac_cpu_runtime_checked.emit(result)
                        except RuntimeError:
                            pass
                    threading.Thread(target=probe_cpu, daemon=True, name='macos-cpu-runtime-check').start()
                if runtime_check is None:
                    return 'checking'
            if not runtime_check.ok:
                return 'runtime_missing'
        if not _runtime_role_available(model, role):
            if model.auto_stage and _readiness_status(model.download_key) in {'FAIL', 'BLOCKED'}:
                return 'load_failed'
            return "unsupported_role"
        if _readiness_status(model.download_key) in {'FAIL','BLOCKED'}:
            return 'load_failed'
        if model.key in {'qwen_aligner','qwen_ultra_head'}:
            from ..recognition.alignment_backend import readiness_matches
            from ..runtime_paths import user_data_root
            try:
                readiness = json.loads((user_data_root() / 'model-readiness' / (str(model.download_key)+'.json')).read_text('utf8'))
            except (OSError, ValueError):
                readiness = {}
            if not readiness_matches(model.key, readiness):
                return 'inference_pending'
        setting_key = {
            "primary": "primary_asr_backend",
            "timeline": "firered_asr_backend",
            "review": "qwen_asr_backend",
        }[role]
        default = {"primary": "moss", "timeline": "local", "review": "api"}[role]
        return (
            "selected"
            if _adapter_backend(model, role) == str(models.get(setting_key, default))
            else "installed"
        )

    def _action_text(self, model: WorkshopModel, state: str) -> tuple[str, bool]:
        if state == "unsupported_role": return "此用途不支持", False
        if state=='platform_unverified':return '当前平台未验证',False
        if model.key in self._removing: return '正在永久删除…', False
        if state == 'platform_unavailable':
            if sys.platform == 'darwin' and _host_platform_tag() == 'darwin-arm64':
                from ..system.macos_compatibility import compatibility_problem, MINIMUM_MACOS
                if compatibility_problem('app', system=sys.platform):
                    return f'需要 macOS {MINIMUM_MACOS} 或更新版本', False
            if model.key in {'haas_ja', 'cohere_transcribe', 'cohere_transcribe_nano'}:
                return '目前仅支持 Windows x64', False
            if model.platforms or model.download_key in MAC_GPU_DOWNLOAD_KEYS:
                return '仅限 Apple Silicon Mac', False
            from ..system.platform_macos import macos_copy
            return macos_copy('尚未适配 macOS', 'Not yet adapted to macOS', 'macOS 未対応'), False
        if state == 'partial': return '补齐缺失文件', True
        if state == 'path_mismatch': return '查看路径并准备模型', True
        if state == 'unreadable': return '请检查目录权限', False
        if state=='checking':return '检查独立环境…',False
        if state=='check_failed':return '检查失败，请重新打开重试',False
        if state=='runtime_missing':return '配置环境',True
        if state=='inference_pending':return '验证可用性',True
        if state=='experiment_unready':return '使用基础Ultra',True
        if state=='load_failed':return '修复 / 重试',True
        if state=='selection_failed':return '重试检查',True
        if state == "planned":
            return "尚未接入", False
        if state == "missing":
            return "下载并准备", True
        if state == "downloading":
            return "查看进度", True
        if state == "downloaded":
            if model.auto_stage:
                # 2026-10-14: an installed helper (日语 CTC) is the user's to turn
                # off and on, like any selected model.
                return ("取消使用" if _auto_stage_enabled(model, self.runtime_settings) else "使用"), True
            return "此用途不支持", False
        if state == "configure":
            return "配置", True
        if state == "configured":
            return "使用", True
        if state == "selected":
            return "取消使用", True
        if state == "language_unused":
            from ..recognition.recognition_choices import spoken_language
            return ({"ja": "日语时不使用", "ko": "韩语时不使用", "es": "西班牙语时不使用", "de": "德语时不使用",
                     "fr": "法语时不使用", "pt": "葡萄牙语时不使用", "it": "意大利语时不使用", "ru": "俄语时不使用"}.get(
                spoken_language(self.runtime_settings), "英语时不使用")), False
        # Reaching "installed" means the selected role has a verified adapter;
        # _model_state already maps capability-only downloads to "downloaded".
        return "使用", True

    def _alignment_combo_value(self, key):
        """The sidebar describes the same effective state as its common card."""
        model = next(m for m in MODELS if m.key == key)
        state = self._model_state(model, 'timeline')
        from ..recognition.qwen_family import head_requested
        name = 'Qwen3 Ultra' if key == 'qwen_aligner' else 'MFA（实验）'
        if key == 'qwen_aligner' and head_requested(self.runtime_settings):
            name = 'Ultra（精修）'
        status = {
            'selected':'当前使用', 'installed':'已就绪', 'missing':'未安装',
            'partial':'文件不完整', 'runtime_missing':'缺运行环境',
            'path_mismatch':'配置或路径不一致',
            'inference_pending':'待验证', 'load_failed':'验证失败',
            'unreadable':'文件无法读取', 'checking':'检查中',
            'downloading':'任务进行中', 'experiment_unready':'实验精修待验证',
        }.get(state)
        if status is None:status = self._action_text(model, state)[0]
        return name, status, state in {'selected','installed'}

    def _refresh_combo(self):
        models = self.runtime_settings.get("models", {})
        moss_ready = {"moss", "firered_vad", "speaker_embedding"} <= self._installed
        # P0/P1: if MOSS files present but its CUDA env is broken, surface "已安装 · 环境异常"
        # so user can "校验并修复" the correct .venv-moss without touching main.
        if moss_ready:
            try:
                from twobyteasr.system.environment import fast_preflight
                fr = fast_preflight("moss")
                if fr is not None and not fr.ok:
                    # files ok but env not healthy (e.g. CPU torch) → mark abnormal
                    moss_ready = False
                    # stash for label logic below
                    self._moss_env_abnormal = True
                else:
                    self._moss_env_abnormal = False
            except Exception:
                self._moss_env_abnormal = False
        else:
            self._moss_env_abnormal = False
        primary_backend = models.get("primary_asr_backend", "moss")
        from ..recognition.qwen_family import canonical_backend, head_requested
        firered_backend = canonical_backend(models.get("firered_asr_backend", "local"))
        firered_ready = "firered_aed" in self._installed
        whisper_ready = "whisper_turbo" in self._installed
        paraformer_ready = "paraformer" in self._installed
        qwen_backend = models.get("qwen_asr_backend", "api")

        if firered_backend in {"qwen_aligner", "mfa_aligner"}:
            timeline_value = self._alignment_combo_value(firered_backend)
        elif firered_backend == "paraformer":
            timeline_value = (
                "Paraformer",
                "已安装" if paraformer_ready else "未安装",
                paraformer_ready,
            )
        elif firered_backend == "whisper_turbo":
            timeline_value = (
                "Whisper",
                "已安装" if whisper_ready else "未安装",
                whisper_ready,
            )
        elif firered_backend in {"cohere_aligner", "cohere_aligner_nano"}:
            cohere_key = "cohere_transcribe" if firered_backend == "cohere_aligner" else "cohere_transcribe_nano"
            timeline_value = (
                "Cohere Transcribe 2" if firered_backend == "cohere_aligner" else "Cohere Transcribe 2 Nano",
                "已安装" if cohere_key in self._installed else "未安装",
                cohere_key in self._installed,
            )
        elif firered_backend == "local":
            timeline_value = (
                "FireRed",
                "已安装" if firered_ready else "未安装",
                firered_ready,
            )
        else:
            timeline_value = ("字幕时间轴", "已关闭 / 仅 TXT", False)

        moss_label = "已安装"
        if getattr(self, "_moss_env_abnormal", False):
            moss_label = "已安装 · 环境异常"
        combo_values = {
            "primary": ("MOSS", moss_label, moss_ready),
            "timeline": timeline_value,
        }
        primary_options = {
            "moss": ("MOSS", moss_ready),
            "firered": ("FireRed", "firered_aed" in self._installed),
            "qwen_local": ("Qwen3-ASR", "qwen_asr" in self._installed),
            "whisper_turbo": ("Whisper Turbo", "whisper_turbo" in self._installed),
            "sensevoice": ("SenseVoice", "sensevoice" in self._installed),
            "paraformer": ("Paraformer", "paraformer" in self._installed),
            "funasr_nano": ("Fun-ASR Nano", "funasr_nano" in self._installed),
            "glm_asr_nano": ("GLM-ASR Nano", "glm_asr_nano" in self._installed),
            "cohere_transcribe": ("Cohere Transcribe 2", "cohere_transcribe" in self._installed),
            "cohere_transcribe_nano": ("Cohere Transcribe 2 Nano", "cohere_transcribe_nano" in self._installed),
            "api": _api_combo_label(models),
        }
        primary_name, primary_ready = primary_options.get(
            primary_backend, (primary_backend, False)
        )
        combo_values["primary"] = (
            primary_name,
            "已安装" if primary_ready else "未安装",
            primary_ready,
        )
        if qwen_backend == "local":
            qwen_ready = "qwen_asr" in self._installed
            combo_values["review"] = ("Qwen3-ASR", "已安装" if qwen_ready else "未安装", qwen_ready)
        elif qwen_backend == "firered":
            combo_values["review"] = ("FireRedASR2-AED", "已安装" if firered_ready else "未安装", firered_ready)
        elif qwen_backend == "whisper_turbo":
            qwen_ready = "whisper_turbo" in self._installed
            combo_values["review"] = (
                "Whisper Turbo",
                "已安装" if qwen_ready else "未安装",
                qwen_ready,
            )
        elif qwen_backend in {"sensevoice", "funasr_nano"}:
            qwen_ready = qwen_backend in self._installed
            qwen_name = "SenseVoice" if qwen_backend == "sensevoice" else "Fun-ASR Nano"
            combo_values["review"] = (
                qwen_name,
                "已安装" if qwen_ready else "未安装",
                qwen_ready,
            )
        elif qwen_backend == "api":
            review_label, qwen_ready = _api_combo_label(models)
            combo_values["review"] = (review_label, "已配置" if qwen_ready else "待配置", qwen_ready)
        else:
            from ..i18n import translate as _iw_translate, current_language as _iw_lang
            combo_values["review"] = ("Qwen3-ASR", _iw_translate("已关闭", _iw_lang()), False)

        reading = self._reading_files()
        for key, (model_name, status, ready) in combo_values.items():
            if reading and status == "未安装":
                status = "检查中"                # not read yet is not 未安装 (2026-12-21)
            self.combo_model_labels[key].setText(model_name)
            status_label = self.combo_status_labels[key]
            status_label.setText(translate(status, current_language()))
            status_label.setProperty("ready", ready)
            status_label.style().unpolish(status_label)
            status_label.style().polish(status_label)
        missing_sizes = []
        recorded = set()

        def add_missing(key, label):
            if key not in self._installed and key not in recorded:
                missing_sizes.append(label)
                recorded.add(key)

        primary_downloads = {
            "moss": ("moss", "MOSS 约 1.7 GB"),
            "firered": ("firered_aed", "FireRed 约 4.4 GB"),
            "qwen_local": ("qwen_asr", "Qwen 约 4.7 GB"),
            "whisper_turbo": ("whisper_turbo", "Whisper Turbo 约 1.6 GB"),
            "sensevoice": ("sensevoice", "SenseVoice 约 0.9 GB"),
            "paraformer": ("paraformer", "Paraformer 约 1.0 GB"),
            "funasr_nano": ("funasr_nano", "Fun-ASR Nano 约 2.4 GB"),
            "glm_asr_nano": ("glm_asr_nano", "GLM-ASR Nano 约 4.21 GiB"),
            "cohere_transcribe": ("cohere_transcribe", "Cohere Transcribe 2 约 4.00 GiB"),
            "cohere_transcribe_nano": ("cohere_transcribe_nano", "Cohere Transcribe 2 Nano 约 0.85 GiB"),
        }
        if primary_backend in primary_downloads:
            add_missing(*primary_downloads[primary_backend])
        if firered_backend == "local":
            add_missing("firered_aed", "FireRed 约 4.4 GB")
        elif firered_backend == "qwen_aligner":
            add_missing("qwen_ultra_aligner", "Qwen3 Ultra 约 1.8 GB")
            if head_requested(self.runtime_settings):
                add_missing("qwen_ultra_head", "Ultra 可选精修文件约 1.7 MB")
        elif firered_backend == "mfa_aligner":
            add_missing("mfa_aligner", "MFA（实验）约 2.2 GB")
            add_missing("mfa_aligner_ja", "MFA 日语文件")
        elif firered_backend == "cohere_aligner":
            add_missing("cohere_transcribe", "Cohere Transcribe 2 约 4.00 GiB")
        elif firered_backend == "cohere_aligner_nano":
            add_missing("cohere_transcribe_nano", "Cohere Transcribe 2 Nano 约 0.85 GiB")
        elif firered_backend == "whisper_turbo":
            add_missing("whisper_turbo", "Whisper Turbo 约 1.6 GB")
        elif firered_backend == "paraformer":
            add_missing("paraformer", "Paraformer 约 1.0 GB")
        review_downloads = {
            "firered": ("firered_aed", "FireRed 约 4.4 GB"),
            "local": ("qwen_asr", "Qwen 约 4.7 GB"),
            "whisper_turbo": ("whisper_turbo", "Whisper Turbo 约 1.6 GB"),
            "sensevoice": ("sensevoice", "SenseVoice 约 0.9 GB"),
            "funasr_nano": ("funasr_nano", "Fun-ASR Nano 约 2.4 GB"),
            "cohere_transcribe": ("cohere_transcribe", "Cohere Transcribe 2 约 4.00 GiB"),
            "cohere_transcribe_nano": ("cohere_transcribe_nano", "Cohere Transcribe 2 Nano 约 0.85 GiB"),
        }
        if qwen_backend in review_downloads:
            add_missing(*review_downloads[qwen_backend])
        if reading and missing_sizes:
            missing_sizes = [tr('正在检查…')]
        if current_language() == "en":
            sizes = ", ".join(label.replace("约", "≈") for label in missing_sizes)
            self.download_estimate.setText(
                "Estimated additional download: " + (sizes or "No download needed")
            )
        else:
            bind_text(self.download_estimate, '预计新增下载：{value0}', value0=ui_literal('、'.join(missing_sizes)) if missing_sizes else tr('无需下载'))
        self._publish_bundle()

    def _set_role(self, role: str):
        if role not in ("primary", "timeline", "review", "api"):
            return
        for button in self.tab_group.buttons():
            if button.property("role") == role:
                button.setChecked(True)  # also closes the optional components tab
                break
        if role == self.browser_role:
            return
        scroll = getattr(getattr(self, '_drag_scroll', None), 'scroll', None)
        if scroll is not None:
            self._role_views[self.browser_role] = _RoleView(
                self.search.text(), frozenset(self._filter_chips), self._sort_mode,
                self.detail_model_key, scroll.verticalScrollBar().value())
            view = self._role_views.get(role, self._first_view)
            with QSignalBlocker(self.search):
                self.search.setText(view.search)
            self._restore_chips(view.chips)
            self._sort_mode = view.sort
            for radio in self._sort_group.buttons():
                if radio.property("sort") == view.sort:
                    with QSignalBlocker(radio):
                        radio.setChecked(True)
                    break
            self.detail_model_key = view.detail or self.detail_model_key
        self.browser_role = role
        if self._ui_built and scroll is not None:
            # A view change is not an inventory change. Do not broadcast a
            # refresh to all three retained pickers or republish the bundle.
            from ..providers.llm_config import secrets_read_once
            memo, self._state_memo = self._state_memo, {}
            try:
                with secrets_read_once():
                    self._refresh_role_subtitle()
                    self._refresh_role_cards(navigation=True)
            finally:
                self._state_memo = memo
        else:
            self.refresh(registry=self._registry, check_status=False)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(view.scroll)
        if self.isVisible():
            from ..design.ui_motion import flush_layout_requests
            flush_layout_requests()

    def _refresh_role_subtitle(self):
        label = getattr(self, "role_subtitle", None)
        if label is None:
            return
        default_text = "按角色组合识别能力；每个角色都可替换、关闭或改用在线 API。"
        if self.browser_role != "api":
            label.setText(default_text)
            return
        models = self.runtime_settings.get("models", {})
        from ..app.ui import ASR_API_PRESETS

        provider = str(models.get("qwen_asr_api_provider", "qwen31_filetrans") or "qwen31_filetrans")
        preset = ASR_API_PRESETS.get(provider, {})
        model_id = str(models.get("qwen_asr_api_model", "") or "")
        (bind_text(label, '当前使用：{value0} · {value1}', value0=tr(preset.get('label', provider)), value1=model_id) if model_id else bind_text(label, '当前使用：{value0}', value0=tr(preset.get('label', provider))))

    def _toggle_sort_filter(self):
        if self.sort_filter_popover.isVisible():
            self.sort_filter_popover.hide()
            return
        button = self.sort_filter_button
        self.sort_filter_popover.adjustSize()
        self.sort_filter_popover.move(button.mapToGlobal(button.rect().bottomLeft()))
        self.sort_filter_popover.show()

    def _api_model_for(self, model: WorkshopModel) -> str:
        """API 卡当前实际型号：活动 provider 用已保存值，否则用预设默认。"""
        if not model.api_preset:
            return ""
        from ..app.ui import ASR_API_PRESETS

        models = dict(self.runtime_settings.get("models", {}) or {})
        active = str(models.get("qwen_asr_api_provider", "") or "")
        if active in api_presets_of(model):
            current = str(models.get("qwen_asr_api_model", "") or "")
            if current:
                return current
        return str((ASR_API_PRESETS.get(card_api_preset(model, models)) or {}).get("model") or "")

    def _scene_changed(self, checked=False):
        if not checked:
            return
        button = self._scene_group.checkedButton()
        if button is None:
            return
        scene = str(button.property("scene") or _DEFAULT_BENCHMARK_SCENE)
        if scene == self._benchmark_scene:
            return
        self._benchmark_scene = scene if scene in _BENCHMARK_SCENES else _DEFAULT_BENCHMARK_SCENE
        QSettings("2ByteASR", "ModelWorkshop").setValue("benchmark_scene", self._benchmark_scene)
        # 场景只改评分口径：排序与筛选语义不变（分数本来就与筛选无关）。
        for card in self._cards.values():
            card.set_reference_role(
                self.browser_role, self._benchmark_scene, self._api_model_for(card.model)
            )
        self._refresh_detail()

    def _sort_changed(self, checked=False):
        if not checked:
            return
        button = self._sort_group.checkedButton()
        if button is None:
            return
        self._sort_mode = str(button.property("sort") or "recommended")
        QSettings("2ByteASR", "ModelWorkshop").setValue("sort_mode", self._sort_mode)
        self._apply_filter()

    def _restore_chips(self, chips):
        self._filter_chips = set(chips)
        for key, chip in self._filter_buttons.items():
            with QSignalBlocker(chip):
                chip.setChecked(not chips if key == "__all__" else key in chips)

    def _set_chips(self, chips):
        self._restore_chips(chips)
        QSettings("2ByteASR", "ModelWorkshop").setValue("filter_chips", list(chips))
        self._apply_filter()

    def _filters_changed(self, _checked=False):
        self._set_chips({key for key, chip in self._filter_buttons.items()
                         if key != "__all__" and chip.isChecked()})

    def _ordered_models(self):
        models = [self._cards[m.key].model if m.key in self._cards else m for m in MODELS]
        if self._sort_mode == "size":
            models.sort(key=lambda item: (item.size, CANONICAL_MODEL_ORDER.index(item.key) if item.key in CANONICAL_MODEL_ORDER else 99))
        else:
            models.sort(key=lambda item: CANONICAL_MODEL_ORDER.index(item.key) if item.key in CANONICAL_MODEL_ORDER else 99)
        return models

    def _card_matches_chips(self, model: WorkshopModel) -> bool:
        chips = self._filter_chips
        if not chips:
            return True
        state = self._model_state(model, self.browser_role)
        online = model_is_online(model)
        if "local" in chips and online:
            return False
        if "online" in chips and not online:
            return False
        if "installed" in chips and state in {"missing", "configure", "planned"}:
            return False
        if "not_installed" in chips and state not in {"missing", "configure"}:
            return False
        return True

    def _apply_filter(self):
        # P0: Sorting and Filtering are completely separate.
        # Sorting only reorders. Filtering changes the visible set.
        # _apply_filter must never drop models just because a sort changed.
        needle = self.search.text().strip().casefold()
        ordered = self._ordered_models()
        visibility = []
        for model in ordered:
            card = self._cards[model.key]
            if self.browser_role not in _browser_groups(model):
                visibility.append((model.key, False))
                continue
            card.set_reference_role(
                self.browser_role, self._benchmark_scene, self._api_model_for(model)
            )
            haystack = " ".join(
                (model.name, model_scene(model), model.mode, model.proof, model.description,
                 " ".join(model_task_badges(model)))
            ).casefold()
            show = (
                model_platform_available(model)
                and (not needle or needle in haystack)
                and self._card_matches_chips(model)
            )
            visibility.append((model.key, show))
        signature = (self.browser_role, tuple(visibility))
        if signature == self._filter_signature:
            return
        self._filter_signature = signature
        # Hidden rows already take zero space. Re-inserting every row on each
        # tab click posts more show events and can move rows past the stretch.
        visible = []
        for index, (key, show) in enumerate(visibility, 1):
            card = self._cards[key]
            if self.card_layout.itemAt(index).widget() is not card:
                self.card_layout.insertWidget(index, card)
            if card.isHidden() == show:
                card.setVisible(show)
                if show and card.isVisible() and isinstance(card, _DeferredModelCard) and card._card is not None:
                    # A newly visible card can change its language grid on the
                    # first resize. Propagate its size hint up the wrapper now.
                    card._card.layout().activate()
                    card.layout().activate()
            if show:
                visible.append(key)
        was_empty = self.detail.isHidden()
        self.empty_label.setVisible(not visible)
        self.detail.setVisible(bool(visible))
        self.compact_details_button.setEnabled(bool(visible))
        if visible and (was_empty or self.detail_model_key not in visible):
            if self.detail_model_key not in visible:
                self.detail_model_key = visible[0]
            if self._state_memo is None:  # a search/filter change outside refresh()
                self._refresh_detail()
        if self.card_layout.isEnabled():
            # Update the scroll range before restoring the destination offset.
            # Do not run processEvents: a queued click must not enter halfway.
            from PySide6.QtCore import QCoreApplication
            self.card_layout.activate()
            QCoreApplication.sendEvent(self._drag_scroll.scroll, QEvent(QEvent.Type.LayoutRequest))
            self.card_layout.activate()
        viewport = getattr(self, '_card_viewport', None)
        if viewport is not None:
            viewport.content_changed()

    def _view_model(self, key: str):
        if not self._ui_built:
            self.detail_model_key = key
            return
        if key not in self._cards or (self.isVisible() and self._cards[key].isHidden()):
            return
        self.detail_model_key = key
        self._refresh_detail()

    def _select_model(self, key: str, *, role: str | None = None):
        """Handle a card click without conflating detail focus and runtime state."""
        model = next((m for m in MODELS if m.key == key), None)
        if model is None:
            return
        self._view_model(key)
        effective_role = role or self.browser_role
        state = self._model_state(model, effective_role)
        if state in {"selected", "installed", "configured", "unsupported_role"}:
            self._request_model_selection(model, state, role=effective_role)

    def _set_workflow_steps(self, steps):
        # Keep both widgets and QLayoutItem wrappers for the page lifetime.
        # Repeated takeAt/deleteLater on role/status transitions exposed a
        # native wrapper-lifetime failure with the pinned PySide runtime.
        units = getattr(self, '_workflow_units', None)
        if units is None:units = self._workflow_units = []
        while len(units) < len(steps):
            unit = QWidget(self.detail_workflow_host)
            row = QHBoxLayout(unit);row.setContentsMargins(0,0,0,0);row.setSpacing(3)
            arrow = QLabel('→', unit);arrow.setObjectName('workshopFlowArrow');row.addWidget(arrow)
            chip = QLabel(unit);row.addWidget(chip)
            units.append((unit,arrow,chip))
            self.detail_workflow_flow.addWidget(unit)
        for index,(unit,arrow,chip) in enumerate(units):
            visible = index < len(steps)
            if visible:
                bind_text(chip,steps[index])
                name = 'workshopFlowChipLast' if index==len(steps)-1 else 'workshopFlowChip'
                if chip.objectName()!=name:
                    chip.setObjectName(name);chip.style().unpolish(chip);chip.style().polish(chip)
                arrow.setVisible(index>0)
            unit.setVisible(visible)
        self.detail_workflow_flow.invalidate()
        self.detail_workflow_host.updateGeometry()

    def _refresh_detail(self):
        model = self._active_haas_variant(self._cards[self.detail_model_key].model)
        self.detail_haas_options.setVisible(model.key == 'haas_ja')
        if model.key == 'haas_ja':
            from ..recognition.haas_backend import configuration
            from ..model_integrity import locked_model
            from .haas_runtime import ARCHIVE_BYTES, RUNTIME_BYTES
            from .model_storage import format_bytes
            config = configuration(self.runtime_settings)
            weight = locked_model(config.model_key)['download_bytes']
            runtime = RUNTIME_BYTES[config.device]
            archive = ARCHIVE_BYTES[config.device] if config.device == 'cuda' else 0
            self.detail_haas_disk.setText(tr('权重 {weight} · 运行库 {runtime} · 首次安装最多约 {total}',
                                          weight=format_bytes(weight), runtime=format_bytes(runtime),
                                          total=format_bytes(weight + runtime + archive)))
            busy = any(self._active_download_dialog(key) for key in model.install_keys)
            self.detail_haas_speakers.setChecked(bool(self.runtime_settings.get('models', {}).get('haas_diarization')))
            self.detail_haas_speakers.setEnabled(not busy and model_platform_available(model))
            self.detail_haas_import.setEnabled(not busy and model_platform_available(model))
            for selector, value in ((self.detail_haas_precision, config.quantization), (self.detail_haas_device, config.device)):
                selector.setCurrentIndex(selector.findData(value))
                selector.setEnabled(not busy and model_platform_available(model))
        language = current_language()
        if hasattr(self, "detail_configure"):
            self.detail_configure.setVisible(bool(model.api_preset))
        state = self._model_state(model, self.browser_role)
        badge = {
            "selected": "当前使用",
            "installed": "已安装",
            "configured": "在线 · 已配置",
            "configure": "在线 · 未配置",
            "missing": "尚未安装",
            "partial": "权重不完整 · 保留已有文件",
            "unreadable": "模型目录无法读取",
            "downloading": "正在下载",
            "downloaded": "此用途不支持",
            "experiment_unready": "基础可用 · 实验精修待验证",
            "unsupported_role": "此用途不支持",
            "selection_failed": "状态检查超时，可重试",
            "planned": "规划中",
            "checking": "正在检查独立环境",
            "check_failed": "模型检查失败，重新打开模型列表可重试。",
            "runtime_missing": "权重已安装 · 环境未就绪",
            "path_mismatch": "模型配置或路径不一致",
            "inference_pending": "文件完整 · 待验证可用性",
            "load_failed": "文件与运行库已准备 · 加载或设备验证未通过",
            "platform_unavailable": "尚未适配 macOS",
            "platform_unverified": "当前平台未验证",
            "language_unused": "",
        }[state]
        if state in {'platform_unavailable', 'language_unused'}:
            badge = self._action_text(model,state)[0]
        auto_ready = (state == "downloaded" and bool(model.auto_stage)
                      and _auto_stage_enabled(model, self.runtime_settings))
        if auto_ready:
            badge = model.auto_stage
        elif state == "downloaded" and model.auto_stage:
            badge = "已安装 · 已停用"
        self.detail_badge.setText(translate(badge, language))
        badge_tone = "ready" if state in {"selected", "installed", "configured"} or auto_ready else "missing"
        if state in {"downloaded", "downloading", "planned"} and not auto_ready:
            badge_tone = "muted"
        self.detail_badge.setProperty("tone", badge_tone)
        self.detail_badge.style().unpolish(self.detail_badge)
        self.detail_badge.style().polish(self.detail_badge)
        content_signature=(model.key,language,self.browser_role,self._benchmark_scene,self._api_model_for(model))
        if getattr(self,'_detail_content_signature',None)!=content_signature:
            self._detail_content_signature=content_signature
            bind_text(self.detail_title, model.name)
            self._refresh_detail_logo()
            from .model_languages import language_support
            self.detail_languages.set_support(language_support(model.key))
            is_online = model_is_online(model)
            size_heading = "本地磁盘占用" if is_online else "本地磁盘占用（预计）"
            size_value = "无需本地下载" if is_online else _install_size_label(model.size)
            self.install_size_card.setText(translate(size_value, language))
            self.install_size_card.setToolTip(translate(size_heading, language) + "\n" + translate(SIZE_NOTE, language))
            self.detail_run.setText(translate(model_mode_text(model), language))
            if model.download_key:
                source = "ModelScope → Hugging Face → 镜像 · 可断点续传"
            elif model.api_preset:
                source = "在线服务 · 需要 API Key"
            else:
                source = "内置"
            self.detail_source.setText(translate(source, language))
            self.detail_description.setText(model_scene(model))
            self.detail_task.setText(" · ".join(model_task_badges(model)))
            workflow = model_workflow(model)
            self.detail_workflow.setText(workflow)
            self.detail_workflow_host.setToolTip(workflow)
            steps = [" ".join(part.split()).replace(" + ", "+") for part in workflow.splitlines()[0].split("→")
                     if part.strip()]
            # Keep it on one line: when the steps would not fit, leave out the
            # input step (音频), which every model starts from.
            metrics = self.detail_title.fontMetrics()
            available = max(260, self.detail.width() - 44)
            needed = sum(metrics.horizontalAdvance(step) * 1.1 + 14 for step in steps) + 22 * (len(steps) - 1)
            if len(steps) > 2 and needed > available:
                steps = steps[1:]
            self._set_workflow_steps(steps)
            is_rec = bool(getattr(model, "recommended", False))
            self.detail_rec_note.setVisible(is_rec)
            self.detail_rec_reason.setVisible(is_rec)
            self.detail_metric_section.setVisible(True)
            if is_rec:
                rationale = {
                    "mai_latest": "微软自报多语言准确度与速度领先，字级时间与说话人一起返回，$0.10 / 小时；免安装、不占显卡。",
                    "mosi_moss_pro": "免安装、不占显卡，云端完成多人转写与说话人区分，适合作为主力转写首选。",
                    "moss": "中文长音频与说话人区分，适合作为第一阶段主力转写。",
                    "firered": "字级时间轴精度适合作为第二阶段字幕时间轴。",
                    "qwen_local": "多语言与专名复核适合作为第三阶段文字复核。",
                    "qwen_aligner": "11 种语言的字/词级对齐，没有 NVIDIA 显卡也能用 CPU 运行，适合作为字幕时间轴。",
                    "mlx_qwen_aligner": "11 种语言的字/词级对齐，在 Apple Silicon 上本机运行，适合作为字幕时间轴。",
                }.get(model.key, "适合当前 2ByteASR 工作流角色。")
                self.detail_rec_reason.setText(translate(rationale, language))
            detail_evidence = (
                _metric_evidence(
                    model, "accuracy", self.browser_role, self._benchmark_scene,
                    self._api_model_for(model),
                ),
                _metric_evidence(
                    model, "speed", self.browser_role, self._benchmark_scene,
                    self._api_model_for(model),
                ),
            )
            bind_text(self.detail_metric_section, translate('2ByteASR 参考指数', language) + ' · ' + _benchmark_scene_label(model_metric_scene(model, self._benchmark_scene), language))
            for bar, evidence in zip(self.capability_rows, detail_evidence):
                bar.set_evidence(evidence)
                bar._track.show()
            if is_online and not detail_evidence[1].get("available"):
                self.capability_rows[1].show_word("云端")
            compatibility = ""
            if model.download_key:
                if model.auto_stage:
                    compatibility = translate('安装后默认用于对应识别步骤；点「取消使用」停用，点「使用」恢复。不会替换现有后端。', language)
                elif not _runtime_role_available(model, self.browser_role):
                    compatibility = translate('模型文件可先下载；当前角色适配尚未完成，不会替换现有后端。', language)
            self.detail_install.setText(compatibility)
            registry = getattr(self, '_registry', None)
            records = [registry.record(key) for key in model.install_keys] if registry else []
            issues = []
            complete_issues = []
            for record in records:
                if not record or not record.missing_files: continue
                missing = record.missing_files
                summary = '、'.join(missing[:8])
                if len(missing) > 8:
                    summary += str(tr('…另有 {count} 项（悬停查看完整路径与清单）', count=len(missing)-8))
                issues.append(f'{record.installation_path}：' + summary)
                complete_issues.append(str(record.installation_path)+'\n'+'\n'.join(missing))
            self.detail_install.setToolTip('\n\n'.join(complete_issues))
            if issues:
                self.detail_install.setText((compatibility + '\n' if compatibility else '') + '\n'.join(issues))
            if registry and registry.error:
                self.detail_install.setText(registry.error)
            self.detail_install.setVisible(bool(self.detail_install.text().strip()))
        if model.key in {'qwen_aligner','mfa_aligner'}:
            snapshot=getattr(self._registry,'alignment_readiness',{}).get(model.key,{})
            reason=snapshot.get('reason') if state not in {'installed','selected'} else ''
            if model.key=='qwen_aligner' and state in {'installed','selected'}:
                from ..recognition.qwen_family import route_note
                reason=route_note(self.runtime_settings)
            bind_text(self.detail_description,model_scene(model)+('\n\n'+reason if reason else ''))
        action_text, enabled = self._action_text(model, state)
        if state == "missing":
            action_text = f"{translate('下载', language)} {model.name}"
        elif action_text == "使用":
            role_name = {"primary": "设为主力转写", "api": "设为主力转写", "timeline": "设为字幕时间轴",
                         "review": "设为文字复核"}.get(self.browser_role, "使用")
            action_text = role_name
        self.detail_action.setText(translate(action_text, language))
        from ..design.presentation import button_role
        self.detail_action.setObjectName('studioButton' if state == 'selected' else 'studioPrimary')
        button_role(self.detail_action, 'secondary' if state == 'selected' else 'primary')
        self.detail_action.style().unpolish(self.detail_action)
        self.detail_action.style().polish(self.detail_action)
        self.detail_action.setEnabled(enabled)
        manageable = self._has_managed_local_files(model)
        self.detail_repair.setVisible(bool(model.download_key))
        self.detail_repair.setEnabled(manageable and state != "downloading" and model.key not in self._removing)
        self.detail_uninstall.setVisible(bool(model.download_key))
        self.detail_uninstall.setEnabled(manageable and not self._model_is_current(model) and model.key not in self._removing)

    def _state_changed(self, event):
        if event.get('reason') in {'selection_changed','task_phase'}:
            self.refresh(registry=self._registry,check_status=False);return
        keys=set(event.get('keys',()))
        if keys:
            from ..runtime_paths import user_data_root
            for key in keys:
                _READINESS_STATUS.pop(str(user_data_root()/'model-readiness'/(str(key)+'.json')),None)
        self._check_registry_in_background(force=True)

    def _begin_selection_check(self, model, state, role):
        if model.key in self._selection_pending:return
        self._selection_failures.pop(model.key,None)
        self._selection_serial += 1
        serial=self._selection_serial
        token=json.dumps(self.runtime_settings.get('models',{}),sort_keys=True)
        self._selection_pending[model.key]=(serial,token)
        from .model_state_events import task_transition
        task_transition('selection:'+str(id(self))+':'+model.key,[model.download_key],'checking',active=True,operation='check')
        self.refresh(registry=self._registry,check_status=False)
        from .model_status_cache import request_registry
        signal=self.selection_checked
        def complete(registry):
            try:signal.emit((model.key,serial,token,role,state,registry))
            except RuntimeError:pass
        request_registry(self.root,complete,force=True)
        QTimer.singleShot(30000,lambda:self._selection_timeout(model.key,serial))

    def _selection_timeout(self,key,serial):
        pending=self._selection_pending.get(key)
        if pending and pending[0]==serial:
            self._selection_pending.pop(key,None)
            from .model_state_events import task_transition
            task_transition('selection:'+str(id(self))+':'+key,[('qwen_ultra_aligner' if key=='qwen_aligner' else key)],'timeout',active=False,operation='check',outcome='timeout')
            self._selection_failures[key]='状态检查超时，已有文件与选择保留。'
            self.refresh(registry=self._registry,check_status=False)

    def _selection_check_done(self, payload):
        key,serial,token,role,previous,registry=payload
        if self._selection_pending.get(key)!=(serial,token):return
        from .model_status_cache import registry_is_current, request_registry
        if (registry is not None
                and token==json.dumps(self.runtime_settings.get('models',{}),sort_keys=True)
                and not registry_is_current(self.root,registry)):
            # Another consumer may publish a newer scan after this final
            # snapshot was queued. Keep this user request and its original
            # timeout; wait for the latest FINAL result without invalidating
            # the shared scan again. Progress snapshots still cannot select.
            signal=self.selection_checked
            def latest_ready(value):
                try:signal.emit((key,serial,token,role,previous,value))
                except RuntimeError:pass
            request_registry(self.root,latest_ready)
            return
        self._selection_pending.pop(key,None)
        from .model_state_events import task_transition
        task_transition('selection:'+str(id(self))+':'+key,[('qwen_ultra_aligner' if key=='qwen_aligner' else key)],'checked',active=False,operation='check',outcome='completed')
        if token!=json.dumps(self.runtime_settings.get('models',{}),sort_keys=True):
            self.refresh(registry=self._registry,check_status=False);return
        if registry is None:
            self._selection_failures[key]='无法完成当前状态检查，可重试。'
            self.refresh(registry=self._registry,check_status=False);return
        if registry is not None:self._registry=registry;self._installed=registry.installed_keys()
        model=next((m for m in MODELS if m.key==key),None)
        state=self._model_state(model,role) if model else 'missing'
        if model and state in {'selected','installed'}:
            self._request_model_selection(model,state,role=role)
        else:
            snapshot=getattr(registry,'alignment_readiness',{}).get(key,{})
            QMessageBox.information(self,tr('模型尚不可用'),snapshot.get('reason') or tr('当前状态未通过可用性检查，请先配置或验证。'))
        self.refresh(registry=self._registry,check_status=False)

    def _perform_action(self, key: str, *, role: str | None = None):
        model = next((m for m in MODELS if m.key == key), None)
        if model is None:
            return
        model = self._active_haas_variant(model)
        self._view_model(key)
        effective_role = role or self.browser_role
        if effective_role == "api":
            # 「在线 API」浏览视角的操作作用于主力转写。此前 role="api" 落进
            # _selection_target 的角色字典直接 KeyError、被 Qt 吞掉——点多少次
            # "使用/取消使用"都没有任何反应（三十四轮用户实录）。
            effective_role = "primary"
        state = self._model_state(model, effective_role)
        if state == "unsupported_role":
            self._request_model_selection(model, state, role=effective_role)
            return
        if state in {"planned", "language_unused"}:
            return
        if state == "downloading":
            self._show_active_download(model.download_key)
            return
        if state=='selection_failed':
            self._selection_failures.pop(model.key,None)
            self._begin_selection_check(model,'installed',effective_role);return
        if state=='experiment_unready':
            self.ultra_base_requested.emit();return
        if model.key in {'qwen_aligner','mfa_aligner'} and state in {'selected','installed'}:
            self._begin_selection_check(model,state,effective_role);return
        if state in {'inference_pending','load_failed'} and model.key in {'qwen_aligner','mfa_aligner'}:
            self.download_combination([model.download_key],model.name,operation='verify',auto_start=True);return
        if state == 'path_mismatch' and model.key == 'qwen_aligner':
            from .alignment_readiness import effective_snapshot
            snapshot = effective_snapshot(self._registry, model.key, self.runtime_settings)
            reason = snapshot.get('reason') or tr('请检查所选时间轴模型的位置。')
            box = QMessageBox(self)
            box.setWindowTitle(tr('模型配置或路径不一致'))
            box.setText(reason)
            prepare = box.addButton(tr('下载并准备'), QMessageBox.ButtonRole.AcceptRole)
            box.addButton(tr('取消'), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is prepare:
                self._download(model)
            return
        if state in {"missing","partial","runtime_missing","inference_pending","load_failed"} and model.download_key:
            self._download(model)
            return
        if state == "configure" and model.api_preset:
            self.api_target_role = effective_role
            self.api_preset_requested.emit(model.api_preset)
            return
        if state == "downloaded" and model.auto_stage:
            enable = not _auto_stage_enabled(model, self.runtime_settings)
            try:
                _set_auto_stage_enabled(model, enable, self.runtime_settings)
            except (OSError, RuntimeError, ValueError) as exc:
                QMessageBox.warning(self, tr('无法保存设置'), str(exc))
            self.refresh()
            self.auto_stage_changed.emit()
            return
        if state in {"selected", "installed", "configured"}:
            self._request_model_selection(model, state, role=effective_role)

    def _selection_target(
        self, model: WorkshopModel, role: str | None = None
    ) -> tuple[str, str] | None:
        role = role or self.browser_role
        if role == "api":
            role = "primary"
        if role == "timeline" and not _local_timeline_supported(model):
            return None
        backend = _adapter_backend(model, role)
        if not backend:
            return None
        setting_role = {"primary": "primary", "timeline": "firered", "review": "qwen"}[role]
        return setting_role, backend

    def _selected_model_key_for_role(self, role: str) -> str | None:
        models = self.runtime_settings.get("models", {})
        if role == "api":
            role = "primary"
        setting_key = {
            "primary": "primary_asr_backend",
            "timeline": "firered_asr_backend",
            "review": "qwen_asr_backend",
        }[role]
        selected_backend = str(models.get(setting_key, ""))
        selected_provider = str(models.get("qwen_asr_api_provider", "qwen31_filetrans"))
        model = model_for_backend(role, selected_backend, selected_provider)
        return model.key if model is not None else None

    def _request_model_selection(
        self, model: WorkshopModel, state: str, *, role: str | None = None
    ):
        requested_role = role or self.browser_role
        target = self._selection_target(model, requested_role)
        if target is None:
            message = (tr("字幕时间戳仅支持已接入的本地时间戳或对齐模型，请选择本地模型。")
                       if requested_role == "timeline" else tr("此模型尚未接入当前用途，请更换模型。"))
            QMessageBox.information(self, tr("无法选择模型"), message)
            return
        if state != "selected" and requested_role in {"primary", "review"}:
            other_role = "review" if requested_role == "primary" else "primary"
            if self._selected_model_key_for_role(other_role) == model.key:
                answer = QMessageBox.warning(
                    self,
                    tr('重复 ASR 证据'),
                    tr('主力转写与文字复核使用同一模型时，无法提供独立 ASR 证据。\n\n默认不推荐这样配置；高级用户仍可继续。'),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
        role, backend = target
        disabled_backend = "none" if role == "primary" else "off"
        self.backend_requested.emit(
            role,
            disabled_backend if state == "selected" else backend,
        )
        if model.api_preset and state != "selected":
            self.api_target_role = role or self.browser_role
            self.api_preset_requested.emit(model.api_preset)
        self.refresh()

    def _download(self, model: WorkshopModel):
        model = self._active_haas_variant(model)
        # 2026-10-15: graphics-card reminder before every local model download
        # (it used to cover Omnilingual 7B only). The first-run chooser asks
        # before it calls download_combination, so that path is not asked twice.
        if not self._confirm_vram([model.download_key]):
            return
        self.download_combination([model.download_key], model.name)

    def _active_haas_variant(self, model):
        if model.key != 'haas_ja':
            return model
        from ..recognition.haas_backend import configuration
        config = configuration(self.runtime_settings)
        return replace(model, download_key=config.model_key, install_keys=(config.model_key,))

    def _change_haas_configuration(self):
        from ..storage.settings import save_runtime_settings
        models = self.runtime_settings.setdefault('models', {})
        previous = models.copy()
        models.update(haas_quantization=self.detail_haas_precision.currentData(),
                      haas_device=self.detail_haas_device.currentData(),
                      haas_diarization=self.detail_haas_speakers.isChecked())
        try:
            save_runtime_settings(self.runtime_settings)
        except (OSError, ValueError) as exc:
            models.clear()
            models.update(previous)
            QMessageBox.warning(self, tr('无法保存设置'), str(exc))
        self.refresh(registry=self._registry, check_status=False)
        self.auto_stage_changed.emit()

    def _confirm_vram(self, keys) -> bool:
        """Remind before a local download when this card is too small. True: go on.

        Only a reminder: 仍然下载 continues (see system/vram_check.py).
        """
        from ..system import vram_check
        if sys.platform == 'darwin' or vram_check.acknowledged(keys):
            return True
        try:
            assessment = vram_check.assess(keys, vram_check.read_gpu_inventory())
        except Exception:  # noqa: BLE001 - a failed check never blocks a download
            return True
        if not assessment.warn:
            return True
        answer = self._ask_vram(assessment)
        if answer == 'keep':
            vram_check.acknowledge(keys)
            return True
        if answer == 'online':
            # Same as the MOSS Pro card: the main window selects it, and opens
            # the key guide when no key is saved yet.
            self.api_target_role = 'primary'
            self.api_preset_requested.emit(vram_check.MOSS_PRO_PRESET)
        return False

    def _ask_vram(self, assessment) -> str:
        """'online' (改用 MOSS Pro 云端), 'keep' (仍然下载) or 'cancel'."""
        from ..system.vram_check import warning_text
        title, body = warning_text(assessment)
        box = QMessageBox(QMessageBox.Icon.Warning, title, body, QMessageBox.StandardButton.NoButton, self)
        box.setObjectName('vramReminder')
        # Roles order the buttons on Windows: the recommendation comes first.
        online = box.addButton(tr('改用 MOSS Pro 云端'), QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton(tr('仍然下载'), QMessageBox.ButtonRole.ActionRole)
        box.addButton(tr('取消'), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(online)
        box.exec()
        return {id(online): 'online', id(keep): 'keep'}.get(id(box.clickedButton()), 'cancel')

    def download_combination(
        self,
        download_keys,
        display_name="所选模型组合",
        *,
        auto_start=False,
        source_mode="AUTO",
        operation="prepare",
        haas_import_file=None,
    ):
        keys = tuple(dict.fromkeys(str(key) for key in download_keys if key))
        if not keys:
            return None
        if any(card.model.download_key in keys for key, card in self._cards.items() if key in self._removing):
            QMessageBox.information(self, tr('模型正在处理'), tr('请等待当前删除范围扫描或删除完成，再下载或修复。'))
            return None
        for existing in self._download_dialogs:
            same_keys = (existing.download_keys == keys)
            running = (existing.process.state() != QProcess.ProcessState.NotRunning)
            if same_keys or (running and operation!='verify' and getattr(existing,'operation','prepare')!='verify'):
                if same_keys and not running:
                    existing.operation=operation
                    existing.haas_import_file = haas_import_file
                    existing.source_combo.setVisible(operation!='verify')
                # P0-7: Surface even if previously hidden (download continues in background)
                existing.showNormal()
                existing.raise_()
                existing.activateWindow()
                if same_keys and auto_start and not running:
                    QTimer.singleShot(0, existing.start)
                if not same_keys:
                    existing.log.appendPlainText(
                        "\n[提示] 已有一个模型准备任务正在运行。为避免重复安装依赖，"
                        "请等待它完成后再开始下一组。"
                    )
                return existing
        representative = next(
            (model for model in MODELS if model.download_key in keys),
            next(model for model in MODELS if model.download_key),
        )
        from ..recognition.haas_backend import VARIANTS, configuration
        haas_key = next((key for key in keys if key in VARIANTS.values()), None)
        if haas_key:
            card = next(model for model in MODELS if model.key == 'haas_ja')
            representative = replace(card, download_key=haas_key, install_keys=(haas_key,))
        dialog = ModelDownloadDialog(
            self.root,
            representative,
            self,
            download_keys=keys,
            display_name=display_name,
            operation=operation,
        )
        if haas_key:
            dialog.haas_device = configuration(self.runtime_settings).device
            dialog.haas_import_file = haas_import_file
        dialog.source_combo.setCurrentIndex(max(0, dialog.source_combo.findData(source_mode)))
        dialog._launch_origin = 'first_use_preset' if auto_start else 'user_model_workshop'
        self._download_dialogs.append(dialog)
        dialog.completed.connect(lambda ok, message, current=dialog: self._download_completed(current, ok, message))
        dialog.destroyed.connect(
            lambda: self._download_dialogs.remove(dialog)
            if dialog in self._download_dialogs else None
        )
        dialog.show()
        dialog.raise_()
        self._sync_download_activity()
        # First-run presets stay one-click. Individual model cards remain idle
        # so users can choose AUTO / MODELSCOPE / HF_MIRROR / HF_OFFICIAL.
        if auto_start:
            QTimer.singleShot(0, dialog.start)
        return dialog

    def _import_haas(self):
        from PySide6.QtWidgets import QFileDialog
        from ..recognition.haas_backend import configuration

        config = configuration(self.runtime_settings)
        source, _ = QFileDialog.getOpenFileName(self, tr('选择与当前量化相符的 Haas 权重'), '',
                                                'GGUF (*.gguf)')
        if source:
            self.download_combination([config.model_key], 'Haas-ja-v1.0', operation='haas_import',
                                      haas_import_file=source, auto_start=True)

    def _repair_selected(self):
        model = self._active_haas_variant(self._cards[self.detail_model_key].model)
        if model.download_key:
            # Repairing a model the user already chose: no graphics-card reminder.
            self.download_combination([model.download_key], model.name)

    def _uninstall_selected(self):
        model = self._cards[self.detail_model_key].model
        self._uninstall_model(model.key)

    def _uninstall_model(self, key: str):
        if key not in self._cards:
            return
        self._view_model(key)
        model = self._active_haas_variant(self._cards[key].model)
        if not model.download_key:
            return
        main = self._find_main_window()
        if main and (getattr(main, '_run_in_progress', False) or
                     (getattr(main, 'worker', None) is not None and main.worker.isRunning())):
            QMessageBox.information(self, tr('任务正在运行'), tr('请先等待任务结束或正常取消任务，再永久删除模型。'))
            return
        if key in self._removing or self._active_download_dialog(model.download_key):
            QMessageBox.information(self, tr('模型正在处理'), tr('请等待当前下载或删除完成。'))
            return
        if self._model_is_current(model):
            QMessageBox.information(
                self,
                tr('正在使用这个模型'),
                tr('请先为当前角色选择另一个模型，再卸载。'),
            )
            return
        from .model_removal import plan_model_removal
        self._removing.add(key)
        self._cards[key].action.setEnabled(False)
        self._cards[key].action.setText(tr('正在扫描删除范围…'))
        def scan():
            try: payload = (key, plan_model_removal(self.root, model.download_key), '', self._removal_companions(model))
            except Exception as exc: payload = (key, None, str(exc))
            try: self.removal_planned.emit(payload)
            except RuntimeError: pass
        threading.Thread(target=scan, daemon=True, name='model-removal-plan').start()

    def _removal_companions(self, model):
        """What goes with this card (2026-10-19): MFA's Japanese model and its own conda runtime.

        Only the MFA card uses either. Other cards keep their single-folder removal.
        """
        if model.key != 'mfa_aligner':
            return None
        from .model_removal import plan_model_removal
        from .model_runtime_cleanup import plan_mfa_runtime_removal
        models = []
        for key in model.install_keys:
            if key == model.download_key:
                continue
            try:
                plan = plan_model_removal(self.root, key)
            except ValueError:
                continue  # not in a managed folder: left alone
            if plan.mode == 'delete' and plan.paths:
                models.append(plan)
        return {'models': models, 'runtime': plan_mfa_runtime_removal()}

    def _model_removal_busy(self, download_key):
        main = self._find_main_window()
        return bool((main and (getattr(main, '_run_in_progress', False) or
                    (getattr(main, 'worker', None) is not None and main.worker.isRunning()))) or
                    self._active_download_dialog(download_key))

    def _confirm_model_removal(self, payload):
        key, plan, error, *rest = payload
        companions = rest[0] if rest else None
        self._removing.discard(key)
        self.refresh()
        model = self._active_haas_variant(self._cards[key].model)
        from .model_removal import plan_model_removal, execute_removal
        from . import removal_prompts
        # 2026-12-10 (user: beginners could not read the old system box with 「逻辑大小」「硬链接」):
        # the same plan, checks and deletion, asked and reported in the candy windows with plain
        # words; the folder and the exact files are behind 「看清单」.
        if error:
            removal_prompts.ask(self, removal_prompts.failure_notice(tr('卸载模型'), tr('无法确定删除范围'), error))
            return
        if self._model_removal_busy(model.download_key) or self._model_is_current(model):
            QMessageBox.information(self, tr('任务正在运行'), tr('请先等待任务结束或正常取消任务，再永久删除模型。'))
            return
        if plan.model_key != model.download_key:
            QMessageBox.information(self, tr('模型选择已变化'), tr('请重新选择需要卸载的版本，再查看删除范围。'))
            return
        # 2026-10-19: the MFA card also owns its Japanese model and its conda runtime.
        extra_models, runtime_plan = [], None
        if companions and plan.mode == 'delete':
            extra_models = list(companions.get('models') or ())
            runtime_plan = companions.get('runtime')
        answer = removal_prompts.ask(self, removal_prompts.model_question(
            model.name, plan, extra_models=extra_models, runtime_plan=runtime_plan))
        choice = answer.choice
        if plan.mode == 'detach' and choice == 'external':
            try: explicit = plan_model_removal(self.root, model.download_key, allow_external_delete=True)
            except Exception as exc:
                removal_prompts.ask(self, removal_prompts.failure_notice(tr('卸载模型'), tr('无法确定删除范围'), str(exc)))
                return
            choice = removal_prompts.ask(self, removal_prompts.external_question(model.name, explicit)).choice
            plan = explicit
        if choice != 'confirm':
            return
        if self._model_is_current(model):
            QMessageBox.information(self, tr('正在使用这个模型'), tr('请先为当前角色选择另一个模型，再卸载。'))
            return
        remove_runtime = bool(runtime_plan is not None and answer.ticked)
        self._removing.add(key)
        self._cards[key].action.setEnabled(False)
        self._cards[key].action.setText(tr('正在永久删除…'))
        def remove(progress):
            try:
                from ..recognition.asr import end_local_asr_session
                busy = lambda: self._model_removal_busy(model.download_key) or self._model_is_current(model)
                release = lambda: end_local_asr_session(force=True)
                result = execute_removal(plan, release=release, busy_check=busy, progress=progress)
                for extra in extra_models:
                    if result.failures:
                        break
                    part = execute_removal(extra, release=release, busy_check=busy, progress=progress)
                    result.removed.extend(part.removed)
                    result.failures.update(part.failures)
                    result.retained.extend(part.retained)
                    result.logical_bytes += part.logical_bytes
                    result.exclusive_bytes += part.exclusive_bytes
                    if result.disk_free_delta is not None and part.disk_free_delta is not None:
                        result.disk_free_delta += part.disk_free_delta
                runtime_result = None
                if remove_runtime and not result.failures:
                    from .model_runtime_cleanup import remove_mfa_runtime
                    runtime_result = remove_mfa_runtime(runtime_plan, busy=busy)
                payload = (key, result, '', runtime_result)
            except Exception as exc:
                payload = (key, None, str(exc))
            try: self.removal_finished.emit(payload)
            except RuntimeError: pass
        from . import model_removal_jobs
        model_removal_jobs.start(model.name, sum(len(p.paths) for p in (plan, *extra_models)), remove)

    def _removal_finished(self, payload):
        from . import removal_prompts
        key, result, error, *rest = payload
        runtime = rest[0] if rest else None  # MFA's conda runtime, when its card asked for it (2026-10-19)
        self._removing.discard(key)
        if self._async_status and key in self._cards:
            self._recheck_keys.update(self._active_haas_variant(self._cards[key].model).install_keys)
        self.refresh()
        self.models_refreshed.emit()
        name = self._active_haas_variant(self._cards[key].model).name if key in self._cards else key
        if error:
            removal_prompts.ask(self, removal_prompts.failure_notice(tr('卸载模型'), tr('{name} 没有卸载成功', name=name), error))
            return
        if removal_prompts.ask(self, removal_prompts.model_result(name, result, runtime)).choice == 'retry':
            QTimer.singleShot(0, lambda: self._uninstall_model(key))

    def _download_completed(self, dialog: ModelDownloadDialog, ok: bool, message: str):
        if getattr(dialog,'operation','prepare')!='verify':
            from ..system.environment import reset_preflight_cache
            reset_preflight_cache()
            self._mac_cpu_probe_result=None
            from ..system.runtime_registry import reset_runtime_registry_cache
            reset_runtime_registry_cache()
        self._recheck_keys.update(str(key) for key in (getattr(dialog, 'download_keys', ()) or ()) if key)
        self._check_registry_in_background(force=True)
        self.refresh(registry=self._registry,check_status=False)
        self._sync_download_activity()
        if ok:
            # 2026-10-16 (user: runtimes 17 GB): drop the superseded runtime and
            # the kept PyTorch installers now, not within six hours (waits for idle).
            maintenance = getattr(self.window(), '_storage_maintenance', None)
            if maintenance is not None:
                maintenance.request_soon()
        # Completion and failure remain in the persistent download dialog. A
        # second native message box duplicated state and reintroduced dark
        # Windows chrome after the task had already finished.

    def _technical_details_text(self, model: WorkshopModel) -> str:
        """Plain-text counterpart for accessibility and lightweight callers."""
        online = model_is_online(model)
        privacy = (
            "在线 API：音频会离开本机，按服务商计费，需要 Key。"
            if online
            else "本地模型：音频留在本机。下载一次后可离线使用。"
        )
        profile = _technical_profile(model)
        api_model = self._api_model_for(model)
        accuracy = _metric_evidence(
            model, "accuracy", self.browser_role, self._benchmark_scene, api_model
        )
        speed = _metric_evidence(
            model, "speed", self.browser_role, self._benchmark_scene, api_model
        )
        location = "云端推理" if online else f"本机运行，占用 {model.size}"
        return (
            f"隐私与费用\n{privacy}\n\n"
            f"适合场景\n{model_scene(model)}\n\n"
            f"模型用途\n{profile.get('purpose', model.description)}\n\n"
            f"网络与位置\n{location}\n"
            f"{'需要联网。' if online else '下载时需要网络；识别可不联网。'}\n\n"
            f"输入与输出\n{profile.get('io', '输入音频；输出字幕流程所需的文字或时间信息。')}\n\n"
            f"主要优点\n{profile.get('strengths', model.description)}\n\n"
            f"主要限制\n{profile.get('limits', '实际效果会受音频质量、语言和硬件配置影响。')}\n\n"
            f"技术说明\n使用方式：{model_mode_text(model)}\n"
            f"同组证据：{accuracy.get('caption', '准确度')} {accuracy['value']}"
            f"（{accuracy['note']}） / "
            f"速度 {speed['value']}（{speed['note']}）\n"
            f"来源：{profile.get('source', model.proof)}"
        )

    def _configure_current_api(self):
        model = self._cards.get(self.detail_model_key)
        if model is not None and model.model.api_preset:
            self.api_configure_requested.emit(model.model.api_preset)

    def _show_technical_details(self):
        import time as _t
        _t0 = _t.perf_counter()
        model = self._cards[self.detail_model_key].model
        # Prefer MainWindow internal ModalHost (no new native HWND, backdrop fade only, card at final size).
        mw = self._find_main_window()
        host_parent = None
        if mw and hasattr(mw, "_modal_host"):
            try:
                host_parent = mw._modal_host.body
            except Exception:
                host_parent = None
        cache_key = (model.key, model.download_key, self.browser_role, self._benchmark_scene, self._api_model_for(model))
        content = self._technical_cache.get(cache_key)
        if content is None:
            content = ModelTechnicalDialog(
                model, host_parent, role=self.browser_role, scene=self._benchmark_scene,
                api_model=self._api_model_for(model),
            )
            self._technical_cache[cache_key] = content
        else:
            content.retranslate(current_language())
        if host_parent is not None and content.parentWidget() is not host_parent:
            content.setParent(host_parent)
        if mw and hasattr(mw, "_modal_host"):
            def _closed():
                pass
            mw._modal_host.show_content(
                content,
                title=translate("技术说明", current_language()),
                size=(710, 650),
                min_size=(590, 500),
                on_closed=_closed,
                retain_content=True,
            )
        else:
            # Fallback: wrap in a lightweight dialog if not hosted (tests/capture).
            from twobyteasr.app.ui import SpringDialog
            host = SpringDialog(self)
            bind_text(host, '{value0} · 技术说明', property='windowTitle', value0=model.name)
            lay = QVBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content, 1)
            host.resize(710, 650)
            host.show()
        _dt = (_t.perf_counter() - _t0) * 1000
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] _show_technical_details({model.key}) -> host ~{int(_dt)}ms")
        except Exception:
            pass

    def _find_main_window(self):
        p = self.parentWidget()
        while p:
            if hasattr(p, "_modal_host"):
                return p
            p = p.parentWidget()
        return None


def _paint_picker_logo(model: WorkshopModel):
    """The vendor logo (or themed placeholder) for a picker card's logo label."""
    def paint(label: QLabel, size: QSize) -> None:
        label.setPixmap(model_tile_pixmap(model, label.width(), label.devicePixelRatioF()))
    return paint


class ModelPickerPanel(QWidget):
    """Shared role-scoped model picker used by the recognition home.

    It intentionally delegates state, downloads, API setup and backend changes
    to ``ModelWorkshopPage`` instead of keeping a second model catalog or a
    second installation path.

    2026-11-12 (user picked design B): a card wall, two cards per row, filter
    chips, the role's recommended models first, one line of copy per card and
    the price on cloud cards. The host shows it without its grey header bar.
    """

    close_requested = Signal()

    ROLE_LABELS = {
        "primary": "主力转写",
        "timeline": "字幕时间轴",
        "review": "文字复核",
    }

    def __init__(self, controller: ModelWorkshopPage, role: str, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.role = role if role in self.ROLE_LABELS else "primary"
        self.cards: dict[str, "PickerCard"] = {}
        self._pinned_keys: list[str] = []
        self._filter = "all"
        self._order: list[str] = []
        self.setObjectName("modelPickerPanel")
        self.refresh_theme_palette()
        self._build()
        self.controller.models_refreshed.connect(self.refresh)
        # Populate from the controller's cached install state before first paint.
        # This is widget-only work; the controller owns all disk scans.
        self.begin_session()

    def refresh_theme_palette(self) -> None:
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        from .model_picker_cards import build_picker_qss
        self.setStyleSheet(emphasis_qss(build_workshop_qss() + build_picker_qss(theme_definition(theme_key()))))
        for card in self.cards.values():
            if not isinstance(card, _DeferredPickerCard) or card._card is not None:
                _paint_picker_logo(card.model)(card.monogram, QSize(34, 34))

    def begin_session(self) -> None:
        """Reset temporary pinning when the cached picker is opened again."""
        self._pinned_keys.clear()
        selected = (self.controller._selected_model_key_for_role(self.role)
                    if hasattr(self.controller, '_selected_model_key_for_role') else None)
        if selected in self.cards:
            self._pinned_keys.append(selected)
        self.refresh()
        self.scroll.verticalScrollBar().setValue(0)

    FIRST_ROWS = 2                      # what the card (680 high) shows before anyone scrolls

    def _first_cards(self) -> list:
        shown = [key for key in self._order if self.cards[key].matches(self._filter)]
        return [self.cards[key] for key in shown[:2 * self.FIRST_ROWS]]

    def settle_first_view(self) -> None:
        """The cards in view, real and laid out, before the panel's picture is taken (2026-12-23).

        User: the real cards appear later than they did. They were built one a turn behind the grey
        placeholders, and faded in only after the panel had landed. The compositor plays the panel's
        motion now, so they are built while it runs. Their state is what the last finished check
        said (「正在检查」 until there is one); the check itself never holds this up."""
        viewport = getattr(self, '_card_viewport', None)
        if viewport is None:
            return
        from ..design.ui_motion import flush_layout_requests
        for card in self._first_cards():
            card.materialize()
        flush_layout_requests()
        for _ in range(3):
            if viewport.show_built():
                return
            for card in self.cards.values():        # a lower card or a larger view than expected
                if card._card is None and not card.isHidden() and viewport._in_view(card):
                    card.materialize()
            flush_layout_requests()

    def _build(self):
        from PySide6.QtWidgets import QButtonGroup, QGridLayout
        from .model_picker_copy import FILTERS, recommended_for
        from .model_picker_cards import PickerCard
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 18, 18)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.title = QLabel(self)
        self.title.setObjectName("pickerTitle")
        title_box.addWidget(self.title)
        self.current_badge = QLabel(self)
        self.current_badge.setObjectName("pickerCurrent")
        title_box.addWidget(self.current_badge)
        self.breadcrumb = QLabel(self)   # kept for callers; the title names the role now
        self.breadcrumb.hide()
        header.addLayout(title_box, 1)
        self.close_button = QPushButton("×", self)
        self.close_button.setObjectName("pickerClose")
        self.close_button.setAutoDefault(False)
        bind_text(self.close_button, "关闭", property="toolTip")
        bind_text(self.close_button, "关闭", property="accessibleName")
        self.close_button.clicked.connect(self.close_requested)
        header.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, label in FILTERS.get(self.role, FILTERS["primary"]):
            chip = bind_text(QPushButton(self), label)
            chip.setObjectName("pickerFilter")
            chip.setCheckable(True)
            chip.setAutoDefault(False)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setChecked(key == "all")
            chip.clicked.connect(lambda _checked=False, k=key: self._set_filter(k))
            self.filter_group.addButton(chip)
            self.filter_buttons[key] = chip
            chips.addWidget(chip)
        chips.addStretch(1)
        layout.addLayout(chips)
        self.scope_note = bind_text(QLabel(self), "字幕时间戳仅支持本地模型，须具备时间戳或对齐能力。")
        self.scope_note.setObjectName("pickerFooterNote")
        self.scope_note.setWordWrap(True)
        self.scope_note.setVisible(self.role == "timeline")
        layout.addWidget(self.scope_note)
        # 2026-10-18: why the Chinese timing models are not used for the
        # spoken language chosen on home (shown for Japanese/English only).
        self.language_note = QLabel(self)
        self.language_note.setObjectName("workshopLanguageNote")
        self.language_note.setWordWrap(True)
        self.language_note.hide()
        layout.addWidget(self.language_note)

        scroll = QScrollArea()
        self.scroll = scroll
        scroll.setObjectName("workshopScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("workshopScrollHost")
        self.cards_grid = QGridLayout(host)
        self.cards_grid.setContentsMargins(0, 2, 8, 2)
        self.cards_grid.setHorizontalSpacing(14)
        self.cards_grid.setVerticalSpacing(14)
        self.cards_grid.setColumnStretch(0, 1)
        self.cards_grid.setColumnStretch(1, 1)
        recommended = recommended_for(self.role)
        by_key = {model.key: model for model in MODELS}
        language = current_language()
        for key in CANONICAL_MODEL_ORDER:
            model = by_key.get(key)
            if (model is None or not model_platform_available(model)
                    or self.role not in _model_roles(model)):
                continue
            online = model_is_online(model)
            card = (_DeferredPickerCard if getattr(self.controller, '_async_status', False) else PickerCard)(
                model, self.role, parent=host, recommended=key in recommended, logo=_paint_picker_logo(model),
                accuracy=_metric_evidence(model, "accuracy", self.role),
                online=online,
                size_text="" if online else ui_literal(_install_size_label(model.size), language),
                diarization="DIARIZATION" in tuple(getattr(model, "asr_capabilities", ()) or ()),
            )
            card.selected.connect(self._select)
            card.action_requested.connect(self._perform_action)
            card.download_requested.connect(getattr(self.controller, "_download_card", lambda _key: None))
            # 三十八轮：主页选择弹窗的"配置"转发给 controller 的同名信号，
            # 由 MainWindow 打开对应服务商的密钥窗口。
            card.api_configure_requested.connect(self.controller.api_configure_requested.emit)
            if key == 'qwen_audio_4':
                card.diarize_toggled.connect(self._set_qwen4_diarize)
                card.far_toggled.connect(self._set_qwen4_far)
            else:
                card.diarize_toggled.connect(self._set_qwen_diarize)
            card.setToolTip(model.description)
            self.cards[key] = card
        self._catalog = [key for key in recommended if key in self.cards] + \
            [key for key in self.cards if key not in recommended]
        scroll.setWidget(host)
        layout.addWidget(scroll, 1)
        if getattr(self.controller, '_async_status', False):
            self._card_viewport = _CardViewport(scroll, self.cards, picker=True)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.footer_note = QLabel(self)
        self.footer_note.setObjectName("pickerFooterNote")
        footer.addWidget(self.footer_note)
        footer.addStretch(1)
        close = bind_text(QPushButton(), "完成")
        close.setObjectName("pickerDone")
        close.setAutoDefault(False)
        close.clicked.connect(self.close_requested)
        footer.addWidget(close)
        layout.addLayout(footer)

    # ------------------------------------------------------------ actions
    def _select(self, key: str):
        if key not in self.cards:
            return
        self.controller._select_model(key, role=self.role)
        self.refresh()

    def _perform_action(self, key: str):
        self.controller._perform_action(key, role=self.role)
        self.refresh()

    def _set_filter(self, key: str):
        self._filter = key
        self._relayout()
        viewport = getattr(self, '_card_viewport', None)
        if viewport is not None:
            viewport.content_changed()
        self.scroll.verticalScrollBar().setValue(0)

    def _set_qwen_diarize(self, enabled: bool):
        """Qwen Audio 3.1 speaker labels: off unless the user turns them on."""
        self._save_card_switch("qwen_audio_diarize", bool(enabled))

    def _set_qwen4_diarize(self, enabled: bool):
        self._save_card_switch("qwen_audio_4_diarize", bool(enabled))

    def _set_qwen4_far(self, enabled: bool):
        """Qwen-Audio-4-ASR's acoustic scene: a microphone nearby unless the user says otherwise."""
        self._save_card_switch("qwen_audio_4_scene", "far_field" if enabled else "near_field")

    def _save_card_switch(self, name: str, value):
        settings = getattr(self.controller, "runtime_settings", None)
        if not isinstance(settings, dict):
            return
        settings.setdefault("models", {})[name] = value
        try:
            from ..storage.settings import save_runtime_settings
            save_runtime_settings(settings)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Cannot save the setting %s", name)

    def ordered_keys(self) -> list[str]:
        """Cards in shown order (selected and pinned first), filtered or not."""
        return list(self._order)

    def _relayout(self):
        grid = self.cards_grid
        while grid.count():
            grid.takeAt(0)
        visible = [key for key in self._order if self.cards[key].matches(self._filter)]
        for index, key in enumerate(visible):
            card = self.cards[key]
            grid.addWidget(card, index // 2, index % 2)  # cards of one row share its height
            card.show()
        for key in self._order:
            if key not in visible:
                self.cards[key].hide()
        rows = (len(visible) + 1) // 2
        for row in range(grid.rowCount()):
            grid.setRowStretch(row, 0)
        grid.setRowStretch(rows, 1)
        language = current_language()
        hidden = len(self._order) - len(visible)
        if hidden:
            (self.footer_note.setText(f"{len(visible)} shown · {hidden} filtered out") if language == "en"
             else bind_text(self.footer_note, "显示 {value0} 个 · 另有 {value1} 个被筛掉", value0=len(visible), value1=hidden))
        else:
            (self.footer_note.setText(f"{len(visible)} models") if language == "en"
             else bind_text(self.footer_note, "共 {value0} 个模型", value0=len(visible)))
        viewport = getattr(self, '_card_viewport', None)
        if viewport is not None:
            viewport.schedule()

    def refresh(self):
        language = current_language()
        role_label = translate(self.ROLE_LABELS[self.role], language)
        (bind_text(self.breadcrumb, f'Recognition plan · {role_label}') if language == 'en' else bind_text(self.breadcrumb, '识别方案 · {value0}', value0=role_label))
        (self.title.setText(f'Choose the {role_label} model') if language == 'en' else bind_text(self.title, '选{value0}模型', value0=role_label))
        selected_name = "尚未选择"
        settings = getattr(self.controller, "runtime_settings", None) or {}
        chosen = (settings.get("models") or {}) if isinstance(settings, dict) else {}
        for key, card in self.cards.items():
            state = self.controller._model_state(card.model, self.role)
            text, enabled = self.controller._action_text(card.model, state)
            if state == "selected":
                selected_name = card.model.name
                if key not in self._pinned_keys:
                    self._pinned_keys.append(key)
            elif state == "missing":
                text = "下载并安装"
            card.set_action_state(text, enabled)
            card.sync_configure_button(state)
            card.set_selected(state == "selected")
            card.set_diarize(bool(chosen.get("qwen_audio_4_diarize", True) if key == "qwen_audio_4"
                                  else chosen.get("qwen_audio_diarize", False)))
            card.set_far(chosen.get("qwen_audio_4_scene") == "far_field")
            if state == "selected":
                card.set_state_badge(translate("正在使用", language), "current")
            elif card.model.api_preset:
                ready = state in {"selected", "configured"}
                card.set_state_badge(translate("已配置" if ready else "未配置", language),
                                     "ready" if ready else "missing")
            else:
                ready = state in {"selected", "installed", "downloaded", "language_unused"}
                badge_text = {'partial': '权重不完整', 'unreadable': '目录无法读取',
                              'runtime_missing': '环境未就绪',
                              'checking': '正在检查', 'check_failed': '检查失败', 'inference_pending': '推理待验证',
                              'load_failed': '加载未通过'}.get(state, "已安装" if ready else "未安装")
                card.set_state_badge(translate(badge_text, language), "ready" if ready else "missing")
        selected_key = self.controller._selected_model_key_for_role(self.role) \
            if hasattr(self.controller, "_selected_model_key_for_role") else None
        if selected_key in self.cards:
            selected_name = self.cards[selected_key].model.name
        language_stage = self._language_stage() if hasattr(self.controller, "runtime_settings") else None
        if language_stage is not None:
            selected_name = translate(language_stage["name"], language)  # the home card's name
        (bind_text(self.current_badge, f'Current: {selected_name}') if language == 'en' else bind_text(self.current_badge, '当前：{value0}', value0=ui_literal(selected_name)))
        if hasattr(self.controller, "runtime_settings"):
            self._refresh_language_note(language_stage)
        # Pin for this opening. Canceling a model must not move the card away
        # under the pointer; begin_session restores the role's order.
        selected = [key for key, card in self.cards.items() if card.property("selected")]
        pinned = selected + [key for key in self._pinned_keys if key not in selected]
        order = pinned + [key for key in self._catalog if key not in pinned]
        if order != self._order:
            self._order = order
            self._relayout()
        elif not self.footer_note.text():
            self._relayout()

    def _language_stage(self):
        """The timeline the home card names for the spoken language, or None."""
        if self.role != "timeline":
            return None
        from ..recognition.recognition_choices import language_timeline, spoken_language
        settings = self.controller.runtime_settings
        return language_timeline(settings.get("models", {}).get("firered_asr_backend", "local"),
                                 spoken_language(settings), settings)

    def _refresh_language_note(self, language_stage) -> None:
        from ..recognition.recognition_choices import spoken_language
        spoken = spoken_language(self.controller.runtime_settings) if self.role == "timeline" else "auto"
        from ..subtitle_rules.european_text import LABELS as european_labels
        if spoken not in ("ja", "en", "ko", *european_labels):
            self.language_note.hide()
            return
        if spoken in european_labels:
            reason = tr("字幕语言是{value0}：FireRedASR2-AED 等中文时间轴模型不用于{value0}，"
                        "单词时间由 Qwen3-ForcedAligner 对齐。", value0=tr(european_labels[spoken]))
        elif spoken == "ja":
            reason = tr("字幕语言是日语：FireRedASR2-AED 等中文时间轴模型不用于日语，"
                        "字词时间由 Qwen3-ForcedAligner 对齐。")
        elif spoken == "ko":
            reason = tr("字幕语言是韩语：FireRedASR2-AED 等中文时间轴模型不用于韩语，"
                        "字词时间由 Qwen3-ForcedAligner 对齐。")
        else:
            reason = tr("字幕语言是英语：FireRedASR2-AED 等中文时间轴模型不用于英语，"
                        "单词时间由 Qwen3-ForcedAligner 对齐。")
        ctc = tr("句首再由日语 CTC 对齐模型校正。") if language_stage and language_stage["ctc"] else ""
        bind_text(self.language_note, "{value0}{value1}{value2}", value0=reason, value1=ctc,
                  value2=tr("要用中文时间轴模型，请先在首页把「字幕语言」改成中文或自动识别。"))
        self.language_note.show()
