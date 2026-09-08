# 验证方法与测试约定

> 宣称"修复/完成"前先读本文。分层验收的 rationale 见 `docs/adr/0004-offscreen-qt-test-strategy.md`。

## 三层验收模型

| 层 | 回答 | 工具 | 结论效力 |
|---|---|---|---|
| 语义层 | 逻辑/状态机对不对 | pytest + `QT_QPA_PLATFORM=offscreen` | 必要非充分；**不构成 UI 正确性结论** |
| 像素层 | 用户会看到什么 | `scripts/verify_*_headed*.py`（真实窗口 + 像素探针） | UI 位置/样式/动效结论的唯一来源 |
| 打包层 | 用户 EXE 里对不对 | 重建 EXE + frozen 进程内审计（Build Truth） | 对用户有效的唯一证据 |

## 跑测试

第69轮新增`--scenario reliability|endurance`，冻结用`--exe dist/studio-reliability-20260908-r3/2ByteASR/2ByteASR.exe`。`reliability`记录真实加载阶段、实际Home关闭重开、首zoom/play与连续30次zoom的GUI间隔、18组起播及18组间断PTS/PCM矩阵、G30轮native像素/WinId和暂停锚点。`TWOBYTEASR_READINESS_VISUAL=1`可单独保存Qt加载页，不把截屏耗时混作正常冷启动基准；Qt加载页截图不能证明native视频。自动失败→重试捕图存在竞态，必须核对图中实际标签。

`endurance --seconds 1200 --rate 1 --tracks both --media <授权素材>`以墙钟连续20分钟后再做seek/热切速/尾声和故意持GUI锁700ms。所有缓存/工程/音频审计仍在tmp。设备端PCM由实际隐藏音频子进程记录，`endpoint_pid`必须为子进程真实PID；每秒保存progress，连续段结束先保存checkpoint，避免后续失败吞掉长测证据。WASAPI loopback另存整设备WAV，`scripts/analyze_audio_loopback.py <验收目录>`做对齐/窗口相关/能量分析；不允许把设备提交PCM称作外放实录。

`feedback`现含default、正负gain、mute、solo、linked-trim五种实际MKV解码与preview PCM样本对照；不只测图JSON。`scripts/verify_studio_build_truth.py <EXE> --output <JSON>`核对metadata、源码文件、归档编译模块和Balatro资源。最终证据与已知失败见[本轮报告](reports/archive/2026-09-studio-startup-audio-login.md)。

2026-09-08 新增固定验收场景：`scripts/verify_theme_track_playback_headed.py --scenario live-edit|web-clock|providers|feedback`，加`--exe dist/studio-live-20260908-r1/2ByteASR/2ByteASR.exe`进入真实冻结进程。场景创建tmp隔离工程/设置；provider场景会使用官方CLI已有会话发送测试设计，不点击登录/退出。四场景顺序运行，Web性能期间不要并行构建/导出/另一个headed实例。

live-edit计数区分ASS提交与真正编译cache miss；120指针帧统计输入→Qt paint，阴影要看20组连续原生帧而非静态终态。web-clock冷计时必须等真正Web帧及mpv上传确认，普通ASS首上传不能充数；数值门与功能checks分开判定。`verify_balatro_frames.py`和`verify_balatro_video.py`比较LIVE与实际MOV解码六帧。最终详细证据见[本轮报告](reports/archive/2026-09-studio-live-timing-providers.md)。

Qt fixture必须关闭所有创建的Studio page，包括没有通过公共helper创建的窗口；否则可能“5 passed”之后进程0xC0000409，不能计为文件通过。feedback源码暂停门已有两次波动，见KI-26；一次通过不覆盖历史失败。

```bash
# 每个文件单独进程跑（重要：单进程连跑大量 Qt 测试会 GDI 耗尽崩溃，pytest 127 闪退 / 0xC0000409）
export DASHSCOPE_API_KEY=sk-local-test-dummy QT_QPA_PLATFORM=offscreen
for f in tests/test_*.py; do
  timeout -k 30 300 .venv-main/Scripts/python.exe -m pytest -q --no-header "$f" || echo "FAIL $f"
done
```

- pytest 配置：`pytest.ini`（`testpaths = tests`）；**1649 个测试 / 181 个文件**（2026-09-01 实测收集）。
- 2026-09-01 全量真相（语义裁决轮后）：**164/179 文件全绿**；剩余 15 个文件的分类表见
  `KNOWN_ISSUES.md` KI-11（GDI 崩溃 7 / 环境超时 1 / live 门控 1 / offscreen 几何 3 /
  AI Style V4 fixture 待重建 3——后者裁决为契约演进非产品 bug，重建归发布计划 AI 轨道）。
- 正规入口 `run_tests.bat`（compile 门 + compileall + pytest + 发布卫生门）；发布前必跑。
- PySide6 测试文件开头统一 `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")`（新测试照抄）；
  但 `tests/test_p0_live_*` 两个 live driver 刻意 pop 掉 offscreen 弹真实窗口（其文件头有说明）。
- 禁止在测试中枚举系统字体（GDI abort 源）；需隔离 QSettings / `LOCALAPPDATA` / secrets
  （本机用户环境变量里有真实 DASHSCOPE key——不隔离会被测试读到，见 KI-12）。
- monkeypatch 目标必须是**拥有该属性的模块**，不是兼容门面（`ui.py` / `studio_ui.py` 拆分后符号已分散）。

## 开发环境（`.venv-main`，2026-09-01 实测可用）

```text
.venv-main/Scripts/python.exe   # Python 3.10.11 + PySide6 6.9.2 + pytest 9.1.1 + PyInstaller 6.22.2
```

依赖来自 `requirements-main.txt`（刻意不含 ASR 引擎/torch——模型运行时按需另装）。
若需重建：`uv venv .venv-main --python 3.10 && uv pip install --python .venv-main/Scripts/python.exe -r requirements-main.txt`
（moss 第二环境按 `scripts/bootstrap_install.ps1`；锁文件 `dependencies.lock.json` environments 段）。

MOSS 第二环境按 `scripts/bootstrap_install.ps1`（或 repair 脚本）建；环境探测/修复逻辑在
`twobyteasr/environment*.py`，preflight 分 fast/deep 两档。

## Headed 像素验证模式（样板：`scripts/verify_p25_3e_windows.py`）

2026-09-08 Studio二次反馈：同一脚本加 `--scenario studio-polish`，冻结加 `--exe dist/studio-polish-20260908/2ByteASR/2ByteASR.exe`。34项覆盖五主题自绘/复用菜单/真实字体像素、连续10ms鼠标输入下的mpv文字位移、单轨/多轨提交和撤销、取消、未发生额外ASS编译、填充工程库两状态/实际打开；8个主题SVG另做包内字节对照。
最新源码 `tmp/theme-track-playback/headed-/20260908-132921/`，冻结UI `frozen-/20260908-133837/`，冻结原反馈 `frozen-/20260908-134010/`。Qt截图只用于UI；mpv截图验证实际媒体字幕，避免把Qt抓不到Direct3D当黑屏。窗口事件+80ms HWND采样仅为排查辅助，不能证明不存在单帧全窗闪黑。
本轮15文件123项定向通过，证据`tmp/studio-polish-regression/`（最终拖动文件复测`final-drag.log`）。正规入口编译通过、2项既有accuracy_consensus断句期望失败，随后无进展90秒取消，仅收割该入口子树；发布卫生仍有旧备份/round46的3项问题，证据`tmp/studio-polish-release-entry/`。

2026-09-08用户主题/轨道增益/播放反馈：`scripts/verify_theme_track_playback_headed.py`生成隔离的1080p60+4:3+16:9三轨AAC素材。无参数验源码，加`--exe dist/feedback-20260908/2ByteASR/2ByteASR.exe`验冻结包；自动隔离配置/工程、跳过首次向导并打开fixture，普通用户启动不受影响。
固定`feedback`场景检查五主题/隐藏Studio显现、真实适配下拉与mpv像素、G与文字输入、撤销/保存重开、1×/2×首尾PCM、暂停恢复/热切速/seek以及实际成片−12dB频率幅度。结果与图片在`tmp/theme-track-playback/headed-/`或`frozen-/`；音频PCM是提交给QAudioSink的字节，不是外部录音。

- `QT_QPA_PLATFORM=windows` + 固定 `QT_SCALE_FACTOR`（避免 DPI 漂移）
- `LOCALAPPDATA` 重定向到 `tmp/<主题>/local-<pid>`（不碰真实用户数据）
- 像素断言用差分 probe（`scripts/overlay_diff_probe.py`：mpv overlay 实际渲染位图 vs 期望区）
- 产物（截图/JSONL）写 `tmp/`，不进仓库根
- `QWidget.grab()` 拍不到 mpv 原生子面 —— 需 PrintWindow + Qt-overlay 合成；无边框窗口对 UIA
  不可定位 —— 所以是 headed harness 而非"模拟点击"

## Build Truth（打包验收，P9A-R1 固化的硬规则）

1. `scripts/build_desktop_exe.ps1 -Clean` 重建 `dist\2ByteASR\2ByteASR.exe`。
2. 在 **frozen 进程内**跑审计（EXE argv 自动开跑 + `twobyteasr/p9a_r*_packaged_audit.py` 模式）。
3. 每次冷启动写 `%LOCALAPPDATA%\2ByteASR\logs\build_identity.json`；设置→关于 可核对 Build ID。
4. frozen 形态的 settings/模型根在 `%LOCALAPPDATA%\2ByteASR`（`runtime_paths.json` 发现式指向既有模型树）。

### 播放/视频图/恢复验收（2026-09-08）

- `scripts/verify_pipeline_hardening_headed.py` 自建12秒三轨素材，隔离QSettings、APPDATA/LOCALAPPDATA与工程库；验证1×/2×、双向seek、混合纳入V1、Ctrl+Shift+P复制、隐藏停采样、片段离场与关停回收，并输出四主题截图到`tmp/pipeline-headed/`。视觉由GPT/Codex直接读图，用户已停用agy。
- EXE沿既有`studio_acceptance_audit`的临时目录守卫，设置`TWOBYTEASR_ACCEPTANCE_SCENARIO=pipeline`选择固定流程。`TWOBYTEASR_ACCEPTANCE_DIR`、`TWOBYTEASR_STARTUP_PROJECT`及APPDATA/LOCALAPPDATA必须位于同一`cwd/tmp`验收目录；argv传入复制的三轨工程，`TWOBYTEASR_STARTUP_OPEN_STUDIO=1`、`TWOBYTEASR_SKIP_FIRST_RUN_WIZARD=1`。不得对真实工程运行此审计。
- `pipeline-acceptance.json`记录EXE BuildIdentity、播放样本、seek确认后的全时钟/解码状态、三轨恢复、0.5秒实际Native成片、关停回收。截图须等待主时钟seek确认和对话框排版，不能只等次视频到帧；`QWidget.grab`黑色原生区域须配合mpv截图判断。
- 针对此批的18个文件132项测试按文件隔离，证据`tmp/pipeline-test/`；新增解码/真实导出/保存故障/诊断设计四文件22项。未将整仓单进程pytest视为可靠验收。
- 若旧EXE占用dist，直接用PyInstaller的独立`--distpath`/`--workpath`构建并交付独立目录；移动前确认占用，PowerShell设`$ErrorActionPreference='Stop'`，移动失败后不得继续清理。2026-09-08首次清理中断触及59个旧资源，已依旧COLLECT清单恢复并逐文件比对；旧清单缺失数0。

历史教训（勿重蹈）：源码层 PASS 对用户 EXE 无效（GROK_P9A 轮整轮结论被推翻）；
frozen 里出过 DLL 冲突、numpy `.pyd` 缺失、`finally: import torch` 吞结果、editable 路径断裂。

## 证据分级与措辞纪律

- 自动化验收默认 `real_user_click=false`；`USER VERIFIED` 是独立门，真人观察优先于自动化结果。
- 报告/plan 里写验收结论时必须注明验证层（offscreen / headed / frozen / 真人）。
- 性能结论用 T0–T6 稳态口径（command-to-quiet），同步回调返回时间 ≠ 用户感知时间
  （P7.1A 的 10ms 与 P7.1B 的 417ms 之差）。
- 性能开关改动：验证真实墙钟（多素材），不只看单阶段速度；新并行必须有串行回退对照。
