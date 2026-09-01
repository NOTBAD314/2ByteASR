# P7 — Full Product / Architecture / Performance / UX Audit

审计日期：2026-08-25（Asia/Shanghai）  
审计仓库：`C:\Users\12\Desktop\2ByteASR`  
分支 / HEAD：`feature/subtitle-studio` / `a52020134bdbd54a86c00e320137e4f285c98a8a`  
阶段边界：只做 INSPECT / TRACE / PROFILE / MEASURE / REVIEW / PLANNING；没有修改 production code。

## 证据等级与审计边界

- **SOURCE VERIFIED**：本轮直接读取当前 checkout 的源码、配置或生成物。
- **MEASURED**：本轮在当前机器上以计时器、进程、磁盘、Qt 事件或 GPU 采样得到的数值。
- **PROFILED**：本轮以函数调用追踪 / instrumentation 得到的调用路径或调用数；插桩会放大绝对耗时，调用数比插桩后的 wall time 更可靠。
- **FORMAL HEADED VERIFIED**：本轮由 Windows headed harness 驱动真实 Qt/mpv/Remotion 路径并截图；仍不等同于真人点击验收。
- **INFERRED**：由源码和实测共同推导，但没有被当前独立实验直接覆盖。
- **NOT VERIFIED**：本轮未实际运行或未获得足够证据。

用户提供的真人反馈是本审计的最高优先级输入，但凡本轮没有真人再次点击复现，仍明确写作“用户报告”，不冒充本轮真人验收。P6.7、P6.8 中的 COMPLETE / PASS / FORMAL HEADED VERIFIED 均没有被当作真人证据。

当前工作树原本即很脏：`git status --short` 约 281 项，65 个 tracked 文件有修改；tracked diff 约 17,036 insertions / 7,717 deletions。**SOURCE VERIFIED**。本轮保留全部无关修改，没有 reset、checkout、clean、stash、commit 或批量格式化。审计仪器仅放在被忽略的 `tmp/p7-audit/`；唯一根目录交付物是本报告。

本轮主要证据：

- `tmp/p7-audit/actions/profile-result.json`：25 个指定动作及一个补充动作的当前 headed instrumentation。
- `tmp/p7-audit/ai-provider/ai-provider-result.json`：当前真实 Google Antigravity CLI Provider 调用。
- `tmp/p7-audit/timeline-scale-result.json`：当前 `WaveformTimeline` 合成规模基准。
- `tmp/p67-runtime/runtime-result.json`、`tmp/p68-runtime/runtime-result.json`：本轮重新执行的 headed Runtime 矩阵。
- `tmp/p7-audit/pages/*.png`、`tmp/p7-audit/actions/*.png`、`tmp/p68-runtime/*.png`：本轮新鲜截图。
- `scripts/profile_gui_performance.py` 本轮在 `_inline_editor is None` 处报 `AttributeError`，因此旧 profiler 不能作为当前完整性能结论；本报告使用独立的 audit-only instrumentation 补齐。**MEASURED**。

---

## 1. Executive Summary

### 核心结论

7950X + RTX 5070 Ti 上仍有“卡”的原因，不是 Python 算力不足，也不是 CPU/GPU 吞吐耗尽，而是**延迟型架构**：UI 线程同步等待 named-pipe IPC、反复把同一 EditSequence 从 dict 解析/校验/再序列化回 dict、一次状态变化触发多套全量 refresh、短命 FFmpeg/Node/Chrome/CLI 进程按需冷启动。等待期间 CPU/GPU 可以很闲，但 Qt event loop 已错过 16–50 ms 的交互预算。**SOURCE VERIFIED + MEASURED + PROFILED**。

本轮最强证据：

1. `sequence_of()` 每次“读取”都 `EditSequence.from_dict()`，随后 `store_sequence()` 再 validate/to_dict 写回（`studio_edit_sequence.py:429-440`）。一次插桩 Razor 路径出现 26 次 `sequence_of`、27 次 `store_sequence`、568 次 `from_dict`、608 次 `to_dict`、2,871 次 validate、19,198 次 `_int_ms`。**PROFILED + SOURCE VERIFIED**。
2. `MpvController._send()` 在调用线程同步打开 named pipe、写 JSON、阻塞读响应并在失败时 sleep 重试（`studio_mpv.py:202-230`）；UI 每 150 ms 轮询 6–7 个属性，播放时每 16 ms 又执行页面级 position/renderer/timeline 路径。**SOURCE VERIFIED**。本轮 Play/Pause 单次同步返回 107.3 ms、18 次 IPC 共 61.6 ms；Seek 虽同步返回 5.2 ms，观察窗最大 event-loop lag 62.5 ms。**MEASURED**。
3. App shell 构造到可见同步耗时 2,796.9 ms，期间最大 event-loop lag 2,795.0 ms、7,642 次 StyleChange、2,992 次 PolishRequest、875 次 LayoutRequest、8 个子进程、17 个线程。**MEASURED**。
4. Advanced renderer 仍是一张 still 启一个 `remotion.cmd`，再进入 Node/Chrome。当前单帧 2.19–2.36 s；3 张 AI card 6.56–6.59 s；7 帧 motion prepare 15.34 s。它是离线渲染路径，不是交互 renderer。**FORMAL HEADED VERIFIED + MEASURED + SOURCE VERIFIED**。
5. 当前真实 AI Provider 健康检查的 `agy.EXE models` 30.3 s 超时且 `authenticated=false`；随后 AI Design 的 2,470 字符 prompt 启动新的 `agy.EXE`，150.2 s 超时并回退本地规则。捕获到 `agy.EXE -> conhost.exe` 以及 timeout 后 `taskkill.exe`，本次无可见窗口；所以“2–3 分钟超时”已复现，“CMD 闪现”本轮没有复现。**MEASURED**。

### 架构决定

| 决定 | 结论 | 证据等级 |
|---|---|---|
| 主框架 | **HYBRIDIZE**：保留 PySide6/Widgets 作为产品壳、表单、列表、对话框和现有业务 UI；将 Studio 的视频合成、Advanced live preview、必要的 timeline/compositor 热区逐步放进 Qt Quick/libmpv render API 或窄 C++ GPU 层 | INFERRED |
| 不做什么 | 不全量重写，不迁移到 Electron/Tauri，不把所有 QWidget 换 QML，不用 QGraphicsView 机械替代当前 custom canvas | INFERRED |
| 第一优先级 | **P7.1 Runtime Performance Foundation**：先消灭 read-on-serialize、同步 mpv IPC、refresh storm、eager shell 构建与冷 capability scan；建立可持续 profiler 和交互预算门禁 | SOURCE VERIFIED + MEASURED |
| Advanced | Studio live preview 使用常驻轻量/GPU renderer；Remotion 作为持久 worker 提供 fidelity still 与 Export，不再每帧/每卡冷启动 | INFERRED |
| AI Provider | UI 只对接常驻 Provider Service，统一 health/stream/cancel/timeout/retry/capability；CLI 仅作为 service 内可替换 adapter，不再由每个 Studio 请求直接 spawn | INFERRED |

### 本轮不能宣称的事

- **NOT VERIFIED**：真实用户重新点击后的主观流畅度改善；本轮没有修代码。
- **NOT VERIFIED**：当前 SenseVoice ASR 的 2 小时 cold/warm wall time、GPU 占用曲线、RTF 和流水线 overlap；本轮没有启动昂贵的完整 ASR。
- **NOT VERIFIED**：真人那次可见 CMD 的确切窗口来源。本轮找到了真实 `agy.EXE -> conhost.exe` 链，但 `visible_windows=[]`。
- **NOT VERIFIED**：GPU 峰值。P7 action 表中的 GPU 是动作结束后的瞬时采样，不是高频 peak trace。

---

## 2. Current Architecture Map

### 当前运行结构

```text
Python / PySide6 main process                                      [long-lived]
└─ Qt GUI thread                                                   [latency critical]
   ├─ MainWindow / app chrome (`ui.py`, 7,739 lines)
   │  └─ QStackedWidget
   │     ├─ Recognition Home + Settings
   │     ├─ Progress / Result
   │     ├─ ModelWorkshopPage
   │     ├─ TermLibraryPage
   │     ├─ RecognitionHistoryPage
   │     └─ SubtitleStudioPage (`studio_ui.py`, 11,491 lines)
   │        ├─ StudioHub / Project Library
   │        ├─ StudioSession + ProjectController + CueController
   │        ├─ StyleController / StyleRecipe / MotionRecipe
   │        ├─ QTable cue model + custom WaveformTimeline QWidget/QPainter
   │        ├─ Clip Assistant / danmaku XML / highlight candidates
   │        ├─ Recognition sheet / PipelineWorker handoff
   │        ├─ Export workspace / render queue
   │        ├─ MpvCanvas + SubtitlePositionOverlay
   │        └─ AdvancedCueOverlay + AdvancedPreviewStateMachine
   │
   ├─ synchronous filesystem work: project JSON, autosave/recovery, settings,
   │  recent-project state, raw overlay files, some font enumeration
   └─ synchronous IPC calls: mpv named pipe; widget/layout/style mutation

Python workers / QThreads                                           [on-demand]
├─ startup-background-ready / encoder-capability-scan
├─ studio-media-ingest -> ffprobe
├─ waveform generation -> FFmpeg
├─ thumbnail generation -> FFmpeg
├─ ASS preview / transform / Advanced preview threads
├─ Studio AI design worker -> AIProvider
├─ PipelineWorker -> ASR service / moss_firered_pipeline
├─ Model download / environment repair workers
└─ StudioRenderQueue worker -> FFmpeg / Remotion export

Persistent child process
└─ mpv.exe --wid + JSON IPC named pipe                              [Studio media lifetime]
   ├─ native video / libass subtitle track
   ├─ overlay ID 0: Advanced frame pixels
   └─ overlay ID 1: Transform interaction pixels

One-shot / burst processes
├─ ffprobe.exe: ingest / duration / stream metadata
├─ ffmpeg.exe: waveform, thumbnail, cover, re-ASR clip, export,
│  startup capability probes and functional encoder probes
├─ nvidia-smi: GPU inventory / driver / encoder decisions
├─ cmd.exe -> node.exe -> Chrome: each Remotion still/render call
├─ agy.EXE or grok.exe -> conhost.exe: each CLI health/request/login
├─ .venv-moss Python workers: MOSS chunks/batches
├─ .venv-firered-llm Python worker: optional FireRed LLM
└─ powershell.exe: install/repair/update paths

Filesystem caches
├─ ASR media cache: path/size/mtime + stage signatures
├─ waveform LOD cache: path/size/mtime
├─ thumbnail JPEG cache
├─ Advanced PNG cache (2 GiB default) + 24-frame memory LRU
├─ project autosave/preview/backup/export folders
└─ provider status cache (memory, 8 minutes)

GPU lifetime
├─ mpv D3D video output                                            [warm while Studio open]
├─ local ASR model session                                         [warm only for Studio project session]
├─ MOSS/FireRed/Qwen/SenseVoice inference                           [backend-dependent]
└─ Chrome/Remotion GPU context                                     [currently cold per one-shot preview]
```

**SOURCE VERIFIED**：`MainWindow` 在 `ui.py:2905-3014` eager 创建主要页面；Studio 通过 `StudioSession`、三个 controller 和多个 mixin 做了抽取，但 `SubtitleStudioPage` 仍承担 renderer ownership、mpv、timeline、AI、recognition、clip、export orchestration。模块抽取方向正确，边界尚未真正成为独立 runtime service。

### 结构健康度

| 区域 | 当前判断 | 证据 |
|---|---|---|
| Project schema / Cue / Style / Evidence | 数据契约清晰、可保留 | SOURCE VERIFIED |
| Command / undo stack | 具备结构化 edit command，值得保留 | SOURCE VERIFIED |
| Studio page ownership | 11,491 行页面仍是高耦合 orchestration god object；controller 与兼容 wrapper 并存 | SOURCE VERIFIED |
| Main app shell | 主要页面 eager 构造，启动时触发巨大 style/layout/polish 浪涌 | MEASURED + SOURCE VERIFIED |
| Renderer routing | Native/Advanced/Transform 有显式 ownership，但三套 geometry/state 的单一事实源不足 | SOURCE VERIFIED + FORMAL HEADED VERIFIED |
| Process abstraction | Windows hidden-process wrapper集中且有审计日志，是正确基础；上层仍过度 one-shot | SOURCE VERIFIED + MEASURED |
| ASR service boundary | `service.run_media_queue()` 已隔离 UI，并有 cancel/event/cache/model session；stage 内仍以整段阶段为主 | SOURCE VERIFIED |

---

## 3. Process / Thread Map

### 长期与按需所有权

| Owner | Thread / process | 生命周期 | 阻塞风险 | 当前事实 |
|---|---|---|---|---|
| Qt app | GUI thread | app lifetime | **最高** | 所有 widget/layout/style、project open、同步 mpv IPC 和 overlay raw-file publish 汇聚于此。SOURCE VERIFIED |
| MainWindow | `startup-background-ready` | startup burst | 中 | 与 eager UI 构造并发；当前 cold shell观察窗新增 17 threads。MEASURED |
| Export capability | `encoder-capability-scan` + 17 个短命 probe（本轮为 8 capability + 9 encoder） | cache miss startup | 中，主要为磁盘/进程竞争 | 后台 thread 不直接堵 UI，但与 project open 重叠。MEASURED |
| Studio media ingest | `studio-media-ingest` -> `ffprobe.exe` | import once | 低/中 | metadata 已异步；ready 回调仍触发 project/timeline/mpv/changed。SOURCE VERIFIED |
| Waveform | Python worker -> one FFmpeg | cache miss | UI 不应阻塞；磁盘/CPU 重 | 本轮 2h FLV cold waveform ready 4.27 s，Python 进程读 200 MiB；FFmpeg CPU 不计入该 CPU 数值。MEASURED |
| mpv | `mpv.exe` | Studio media lifetime | **高：IPC caller 同步** | 子进程本身应保留，但 IPC 应迁出 UI，并改事件订阅。SOURCE VERIFIED |
| Advanced preview | Python thread -> `cmd.exe -> node/Chrome` | each cache miss/frame | 高延迟/高抖动 | 当前一帧约 2.2 s；无常驻 browser。MEASURED |
| AI design | Python worker -> `agy.EXE -> conhost.exe` | each request | 高延迟/不可观测 | 当前 150.2 s timeout，之后 `taskkill.exe`。MEASURED |
| Recognition | `PipelineWorker` QThread -> service | task lifetime | UI 隔离较好；stage 流水不足 | 当前配置 SenseVoice primary、timeline off、review off、AI grouping via Antigravity CLI。SOURCE VERIFIED |
| Local ASR session | in-process GPU model | queue or Studio lifetime | 显存占用；加载抖动 | Studio project session可持久复用 Qwen/FunASR 模型；普通 queue结束释放。SOURCE VERIFIED |
| MOSS | external Python worker(s) | chunk/batch | GPU/进程启动 | 180 s chunk、20 s overlap，可 1–2 worker；本轮未实际 profile。SOURCE VERIFIED / NOT VERIFIED performance |
| Render queue | Python worker -> FFmpeg/Remotion | export jobs | 非交互后台 | 架构可保留；导出实际吞吐本轮未 profile。SOURCE VERIFIED / NOT VERIFIED performance |

### IPC 与数据复制

- Qt ↔ mpv：JSON over Windows named pipe，每条 command 独立打开 pipe并同步读回。**SOURCE VERIFIED**。
- Qt/Advanced ↔ mpv overlay：QImage 转 ARGB32 → alpha mask/QRegion → crop → Python `bytes` → 同步写 `.rgba` → `overlay-add` IPC。**SOURCE VERIFIED**。
- Python ↔ Remotion：props JSON + CLI arguments + PNG file。**SOURCE VERIFIED**。
- Python ↔ AI CLI：完整 prompt 作为 `-p` 命令参数，stdout/stderr 只在进程退出后读取；无 streaming。**SOURCE VERIFIED + MEASURED**。
- Python ↔ ASR external workers：manifest / WAV / JSON / stdout progress；按 backend 使用。**SOURCE VERIFIED**。

---

## 4. Current Hot Paths

### P0 热路径

1. **EditSequence read performs parse + validation + write**  
   `studio_edit_sequence.sequence_of()` (`429-434`) 每次从 `project.edit_sequence` 重建对象，随后 `store_sequence()`。这个 helper 被 timeline paint、duration、candidate lane、playhead mapping、Clip Assistant 状态和 sequence mapper 高频调用。**SOURCE VERIFIED**。Razor 插桩观察到 26 次 `sequence_of` / 27 次 `store_sequence`，Seek 500 ms 观察窗有 10 次，Preset 有 6 轮 validation/serialization 链。**PROFILED**。

2. **Synchronous mpv named-pipe calls on GUI thread**  
   `_send()` (`studio_mpv.py:202-230`) 是阻塞 round-trip；`MpvCanvas._reconcile_position()` (`studio_ui.py:2540-2578`) 每 150 ms 连续查询 video params、duration、pause、speed、EOF、idle、time-pos/playback-time。Play/Pause 观察窗 18 IPC / 61.6 ms；普通 style/property 操作也出现 6–20 次 IPC。**SOURCE VERIFIED + MEASURED**。

3. **60 Hz position path is page orchestration, not a cheap clock update**  
   `_position_changed()` (`studio_ui.py:9456-9518`) 更新 label、timeline、slider、follow-playhead、扫描 cues、重启 Advanced timer，并调用 `ensure_active_subtitle_renderer()`；后者再做 route/visibility/raise/geometry/trace/可能刷新 ASS。**SOURCE VERIFIED**。

4. **Structural edit fans out to full model/UI refresh**  
   `StudioCueController.changed()` (`studio_cue_controller.py:268-292`) 重建 cue lookup 和 manual baselines、refresh model、timeline reindex、启动 QC/visual/render/autosave、再次 select cue、刷新 Clip Assistant。`select_cue()` 又写入多组 editor controls，且在常见分支两次 `_load_style_inspector()`（`230` 与 `237`）。**SOURCE VERIFIED**。

5. **Advanced/Transform pixels cross the native-plane boundary through disk and IPC**  
   `publish_compositor_overlay()` (`studio_ui.py:2291-2369`) 在 GUI thread 做 image conversion、alpha bounds、copy、`write_bytes` 和 `overlay-add`。这条路径适合低频静态 overlay，不适合 60 fps 动效。**SOURCE VERIFIED**。

### 次级热路径

- App cold start eager 创建 Home、Workshop、Term Library、History、Studio 等主要页面，并在一个 observation window 触发 7,642 StyleChange / 2,992 PolishRequest。**MEASURED + SOURCE VERIFIED**。
- Project open 同步 load/validate/recovery、cue model/timeline/speaker/QC/layout restore、select cue、font availability、mpv load，再调度 waveform。**SOURCE VERIFIED**；当前 open return 991.4 ms。**MEASURED**。
- `WaveformTimeline.paintEvent()` 已只画 visible cues，但每个可见 cue 每帧重新做 QFontMetrics bounding/elide；声明的 `_text_layout_cache` 没有用于 paint text。**SOURCE VERIFIED**。
- Video segments、clip candidates、markers 在 paint helper 中全量遍历；非线性 waveform 每 paint 遍历所有 sequence segments并 concatenate。**SOURCE VERIFIED**。
- Font popup 本轮同步返回 88.7 ms，观察窗 93 paint / 60 layout / 11 style change；当前仍有 font family enumeration 与大量 popup widget状态。**MEASURED + SOURCE VERIFIED**。
- Recognition sheet 单次打开观察窗 224 paint / 69 layout / 60 style / 60 polish，说明局部动态 QSS/polish 仍是明显浪涌。**MEASURED**。

---

## 5. Performance Measurements

### 测量环境与限制

- 当前真实媒体：9,273,779,557 byte、2560×1440、约 2:01:38 的 FLV；保留工程含 3 cues。**SOURCE VERIFIED**。
- `CPU` 为 Python 主进程在观察窗中的单核等效占用，可超过 100%；不含 FFmpeg/Chrome 等 child CPU。`GPU` 为动作结束后的瞬时利用率，不是峰值。**MEASURED**。
- `Lag` 是观察窗最大 Qt event-loop delay；`Total` 包含动作后短观察窗，因此不是用户只等待 callback 的时间。**MEASURED**。
- `P/L/S/Po` = Paint / LayoutRequest / StyleChange / PolishRequest；`Proc/Thr` = 新进程 / 新线程。
- 2h import 是同一进程内已打开同媒体后的 warm attach/probe；不能称为 cold import。Waveform cold 数据来自首次打开路径，后续 import waveform 是 cache hit。**MEASURED**。

### 25 项动作画像（另含 5b cache-hit 补充）

| # / Action | Sync ms | Async ready ms | Total ms | Max lag ms | CPU % | GPU after % | Disk R/W MiB | Proc/Thr | P/L/S/Po | IPC count/ms | 结论 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 App cold shell construct→visible | 2796.9 | 0 | 3400.1 | 2795.0 | 54.2 | 5 | 21.57 / 5.90 | 8 / 17 | 126/875/7642/2992 | 0/0 | 同步 shell 构造严重超预算 |
| 2 Open existing project | 991.4 | 90.1 | 1390.6 | 990.1 | 64.1 | 8 | 13.76 / 0.25 | 10 / 18 | 503/119/541/271 | 17/267.6 | capability scan 与 open 有归因重叠 |
| 3 Import 2h FLV (warm same media) | 38.4 | 54.2 | 171.0 | 45.3 | 82.2 | 10 | 0.05 / 0.02 | 2 / 7 | 183/57/0/0 | 8/19.4 | 仅证明 warm ingest/attach，不是 cold ready |
| 4 First video frame after seek | 7.0 | 26.9 | 86.7 | 15.2 | 90.1 | 8 | 2.01 / 0.03 | 0 / 0 | 27/20/0/0 | 2/22.6 | current headed fixture 达到 <1 s |
| 5 Waveform cold ready | 0.0 | 4267.8 | 4342.7 | 18.5 | 63.0 | 9 | 200.07 / 3.16 | 0 / 0* | 1350/1533/0/0 | 156/45.0 | async UI 尚可；child 已在前一路径启动 |
| 5b Import waveform cache hit | 0.0 | 1.2 | 72.7 | 20.8 | 128.9 | 7 | 0 / 0 | 0 / 0 | 40/32/0/0 | 0/0 | key/cache 命中有效 |
| 6 Timeline first `grab()` | 124.2 | 0 | 171.6 | 122.1 | 109.3 | 8 | 0 / 0 | 0 / 0 | 20/221/0/0 | 6/1.5 | 当前完整 Studio 首画超 100 ms |
| 7 Seek | 5.2 | 0 | 130.3 | 62.5 | 83.9 | 7 | 0 / 0 | 0 / 0 | 27/25/0/0 | 7/1.9 | callback 快，但后续 event burst 卡帧 |
| 8 Play/Pause | 107.3 | 0 | 244.5 | 50.9 | 63.9 | 8 | 0 / 0.08 | 0 / 0 | 85/61/0/0 | 18/61.6 | 同步 IPC 是主要直接成本 |
| 9 Select cue | 4.0 | 0 | 126.8 | 58.6 | 73.9 | 8 | 0 / 0 | 0 / 0 | 64/31/2/2 | 6/1.9 | 控件/renderer/timeline 后续浪涌 |
| 10 Drag cue | 19.0 | 0 | 150.2 | 58.4 | 83.2 | 6 | 0 / 0 | 0 / 1 | 67/27/2/2 | 10/22.4 | 仍有 ASS preview thread + IPC |
| 11 Razor | 19.4 | 0 | 141.9 | 44.0 | 88.1 | 6 | 0.02 / 0 | 0 / 0 | 36/36/1/0 | 6/1.3 | 非插桩 callback尚可；内部重复状态工作严重 |
| 12 Undo | 16.5 | 0 | 137.1 | 44.8 | 91.2 | 9 | 0.01 / 0 | 0 / 0 | 38/30/0/0 | 0/0 | UI burst 而非命令本体慢 |
| 13 Redo | 16.9 | 0 | 140.8 | 44.3 | 88.8 | 9 | 0.01 / 0 | 0 / 0 | 38/32/0/0 | 6/1.2 | 同上 |
| 14 Transform drag | 15.1 | 0 | 137.5 | 50.6 | 102.3 | 8 | 0.01 / 0 | 0 / 2 | 64/22/1/1 | 4/13.4 | 2 ASS/preview threads |
| 15 Transform resize | 14.5 | 0 | 166.1 | 58.4 | 65.8 | 8 | 0.01 / 0 | 0 / 2 | 64/22/1/1 | 10/31.9 | mpv/preview round-trip更多 |
| 16 Fill change | 11.8 | 0 | 149.3 | 65.3 | 73.3 | 8 | 0.01 / 0 | 0 / 1 | 60/33/1/1 | 10/26.3 | 后续 lag 未达 <100 ms 体验目标 |
| 17 Stroke after Gradient | 15.9 | 0 | 283.5 | 57.1 | 82.7 | 7 | 0.02 / 0.02 | 1 / 5 | 122/69/1/2 | 20/35.8 | 触发 Advanced still，且绑定失真 |
| 18 Gradient change | 14.1 | 0 | 278.2 | 52.7 | 73.0 | 7 | 0.01 / 0 | 0 / 1 | 105/80/1/1 | 16/21.3 | 进入 Advanced 路由 |
| 19 Font popup | 88.7 | 0 | 213.3 | 34.9 | 80.6 | 8 | 0 / 0.01 | 0 / 0 | 93/60/11/0 | 12/2.8 | 首次反馈接近 100 ms |
| 20 Apply preset | 17.0 | 0 | 139.1 | 72.4 | 56.2 | 7 | 0.01 / 0.01 | 0 / 1 | 61/19/1/1 | 10/30.5 | read/refresh/IPC 聚合造成滞后 |
| 21 Switch tool tab | 2.7 | 0 | 127.7 | 14.4 | 85.6 | 7 | 0 / 0 | 0 / 0 | 76/53/0/0 | 6/1.5 | 17 show / 97 hide，视觉成本高 |
| 22 Open Clip Assistant | 22.9 | 0 | 151.6 | 22.2 | 82.4 | 7 | 0.01 / 0 | 0 / 0 | 77/53/0/0 | 6/1.4 | 246 show / 17 hide，eager reveal 很重 |
| 23 Analyze recording local pass | 127.8 | 0 | 184.2 | 127.6 | 93.3 | 7 | 0.91 / 0 | 0 / 0 | 18/22/0/0 | 6/2.0 | 当前仅本地 XML candidate discovery；provider ranking 未测 |
| 24 AI design dispatch only | 23.6 | 0 | 104.1 | 14.2 | 120.1 | 6 | 0 / 0 | 0 / 1 | 60/46/0/0 | 6/1.5 | audit stub 只测 dispatch，真实 completion 见下表 |
| 25 Recognition sheet | 14.1 | 0 | 199.9 | 63.6 | 78.2 | 6 | 0 / 0 | 0 / 0 | 224/69/60/60 | 12/2.9 | 动态 style/polish 浪涌 |

以上均为 **MEASURED**，但不是真人点击验收。

### 重复交互、renderer 与 Provider

| 测项 | 当前结果 | 证据 |
|---|---:|---|
| P6.7 117 次普通交互 | median 23.20 ms；p95 44.92 ms；max 67.17 ms；3 次 >50 ms；0 次 >100 ms | FORMAL HEADED VERIFIED + MEASURED |
| Delete+Undo | median 71.94 ms；p95 124.69 ms | FORMAL HEADED VERIFIED + MEASURED |
| T/Escape | median 138.59 ms；p95 155.20 ms | FORMAL HEADED VERIFIED + MEASURED |
| Project open return | 1,302.8 ms（P6.8 matrix）；独立 P7 profile 为 991.4 ms | FORMAL HEADED VERIFIED + MEASURED |
| mpv ready | 604.9 ms | FORMAL HEADED VERIFIED + MEASURED |
| Forced Gradient still | 2,191.8–2,364.7 ms | FORMAL HEADED VERIFIED + MEASURED |
| AI A/B/C 3 stills | 6,560.3–6,590.9 ms | FORMAL HEADED VERIFIED + MEASURED |
| AI motion 7 frames | 15,337.6 ms | FORMAL HEADED VERIFIED + MEASURED |
| Antigravity validation | 30.297 s；CLI installed=true, authenticated=false；`models` timeout | MEASURED |
| Antigravity AI Design | 150.200 s；provider-backed=false；local fallback；7 related processes；0 visible windows | MEASURED |

### 利用率解释

P7 普通动作结束后的 GPU 瞬时值多为 5–10%；本轮独立 `nvidia-smi` 显示 RTX 5070 Ti 总显存 16,303 MiB、当时使用 4,454 MiB、GPU utilization 0%。**MEASURED**。这不证明动作峰值低，但与“等待不是持续 GPU 计算”一致。同步 named-pipe、process startup、filesystem、Qt layout/style 和 Python object churn 都是串行 latency；它们不会自动把 16 核/32 线程 CPU 或 GPU 填满。**INFERRED**。

---

## 6. Main-thread Blockers

### 静态 Qt mutation 搜索

对当前 `twobyteasr/*.py` 的调用点计数（词法计数，不等于运行频率）：

| API | Calls | 主要文件 |
|---|---:|---|
| `addWidget()` | 1,244 | `ui.py` 236；`studio_workspace.py` 180；`studio_ui.py` 177；`model_workshop.py` 137 |
| `hide()` | 219 | `studio_ui.py` 43；`ui.py` 41；`studio_workspace.py` 25 |
| `update()` | 204 | `studio_ui.py` 75；`ui.py` 18 |
| `setStyleSheet()` | 133 | `ui.py` 54；`studio_ui.py` 20；glossary 15 |
| `show()` | 87 | `ui.py` 18；`studio_ui.py` 18 |
| `clear()` | 79 | `studio_ui.py` 17；`ui.py` 16 |
| `polish()` lexical calls | 75 | `ui.py` 36；Workshop/Glossary/Review/Recognition |
| `raise_()` | 48 | `ui.py` 13；`studio_ui.py` 9 |
| `setGeometry()` | 41 | `ui.py` 15；`studio_ui.py` 10 |
| `unpolish()` | 37 | `ui.py` 18；Workshop/Glossary/Review |
| `deleteLater()` | 33 | `studio_ui.py` 11；glossary 9 |
| `resize()` | 25 | `ui.py` 10；`studio_ui.py` 5 |
| `processEvents()` | 15 | `ui.py` 7；runtime audit 5 |
| `setModel()` | 12 | `studio_ui.py` 8 |
| `adjustSize()` | 7 | UI/Glossary/Workshop |
| `repaint()` | 1 | `ui.py` |

**SOURCE VERIFIED**。静态数量本身不是 bug；运行证据中的 StyleChange/Polish/Layout 风暴才说明某些调用被放进了高频路径。

### 可定位的阻塞点

| Blocker | Call site | 为什么阻塞 | 建议边界 |
|---|---|---|---|
| EditSequence parse/validate/store | `studio_edit_sequence.py:429-440` | read 变 mutation，且复杂度随 segment/candidate/marker 增长 | Project runtime 持有一个 validated `EditSequence` object；只在 command commit/save 时 serialize |
| mpv command | `studio_mpv.py:202-230` | GUI thread 同步 pipe open/write/read/sleep | 单一 mpv actor thread + command queue + coalescing + property observe events |
| mpv property polling | `studio_ui.py:2540-2578` | 每 50–150 ms 6–7 round trips | `observe_property` 推送；一个状态 snapshot/frame |
| overlay publish | `studio_ui.py:2291-2369` | QImage copy/mask/crop/bytes/disk/IPC | GPU texture compositor；过渡期由 worker memory-map/ring buffer |
| project open | `studio_project_controller.py:326-555` | deserialize/recovery/build/select/font/mpv 在同步 open 内串联 | 300 ms shell transaction；模型/风险/font/cache/preview 分层 hydration |
| full cue refresh | `studio_cue_controller.py:268-292` | rebuild lookup/model/timeline/QC/render/autosave/select | state transaction + dirty domains + one frame commit |
| style apply | `studio_style_controller.py:2078-2235` | style/recipe dual data、command、full changed、Advanced queue | canonical VisualStyle state + scoped diff command |
| startup capability scan | `studio_render.py:357-418` | 17 one-shot process/reader threads与冷启动争抢 I/O | 安装时/设置页扫描；启动只读 versioned cache，低优先级 idle refresh |
| font enumeration | `studio_fonts.py` / `font_system.py` | 系统 font DB + popup model/state | process-lifetime indexed cache，font change event才 invalidate |

UI thread 上没有发现完整 waveform decode 或 Remotion wait 直接执行；这些已有 worker，这是应该保留的部分。问题是 worker 完成后的 callback 仍会触发过宽的 GUI transaction。**SOURCE VERIFIED**。

---

## 7. Signal / Refresh Storms

### 当前 fan-out

```text
Razor / structural command
  -> QUndoStack command.changed
  -> SubtitleStudioPage._sequence_changed
     -> CueController.model_changed -> changed
        -> rebuild cue lookup + manual baselines
        -> cue_model.refresh
        -> timeline.reindex_project
        -> start QC / visual / render / autosave timers
        -> select_cue
           -> editor fields + table + timeline + style inspector (often twice)
           -> Transform sync/publish
           -> renderer ownership check
        -> Clip Assistant project status -> sequence_of(parse+store)
     -> refresh edit playback + timeline viewport/playhead
     -> possible synchronous seek IPC
```

**SOURCE VERIFIED**。插桩 Razor 的 1.1 s instrumented observation 中，sequence validation/serialization 占据最密集调用；插桩放大了 wall time，但 19,198 次 `_int_ms` 与数百次 from/to_dict 说明它不是一次必要 refresh。**PROFILED**。

```text
Seek / Play
  -> synchronous mpv command
  -> 16 ms interpolated visual tick
  -> _position_changed
     -> timeline dirty rect
     -> renderer route/visibility/geometry/trace
     -> slider/label/follow-playhead
     -> O(N) active-cue scan(s)
  -> 150 ms reconcile timer
     -> 6–7 synchronous mpv get_property calls
```

**SOURCE VERIFIED**。Play/Pause 的 18 IPC / 61.6 ms 和 Seek 后 62.5 ms event-loop lag与此一致。**MEASURED**。

其它动作：

- **Preset / Fill / Stroke / Gradient**：controls → preview → `_apply_style` → undo command → `_changed` → model/timeline/select/renderer/autosave；Advanced 时再 queue still。Preset 插桩有 42 from_dict + 42 to_dict，且 6 次 mpv property round-trip。**PROFILED + SOURCE VERIFIED**。
- **Transform drag/resize**：24 ms timer + position proxy + ASS preview threads + compositor publish + style command；当前观察窗 4–10 IPC、2 threads。**MEASURED + SOURCE VERIFIED**。
- **T / Escape**：切换 Transform visibility、sync geometry、raise、compositor publish、renderer ownership；20 次重复矩阵中 median 138.6 ms。**FORMAL HEADED VERIFIED + MEASURED**。
- **AI Apply**：AI worker result → StyleRecipe validation → presentation command → current full changed path → Advanced still request → PNG read → overlay publish。**SOURCE VERIFIED**；真正 Provider completion当前失败，apply-success端到端 **NOT VERIFIED**。

### 推荐状态事务

```text
begin StateTransaction(action_id)
  mutate canonical project/runtime objects
  mark dirty: {cue_model, cue_rows, timeline_index, timeline_pixels,
               native_ass, advanced_frame, transform, qc, autosave, clip_status}
commit once per UI frame
  emit one immutable StateDelta
  each subscriber consumes only its dirty domain
  coalesce mpv commands and latest-only preview requests
  enqueue persistence/autosave after UI commit
```

规则：相同值不写；read 不得 serialize；selected cue 只加载一次 inspector；playhead tick 不做 project mutation；renderer owner 只在 cue/route/visibility边界变化时重算；高于 50 ms 的工作不得占 GUI thread。**INFERRED**。

---

## 8. Timeline Architecture

### 当前优点与问题

- 没有 QWidget-per-cue；是单个 custom QWidget/QPainter。**SOURCE VERIFIED**。
- Cues 按 start 排序并维护 prefix-max-end，visible window 用 bisect；正常密度只画可见 cues。**SOURCE VERIFIED**。
- Waveform 是 disk-backed multi-resolution LOD/read-window，方向正确。**SOURCE VERIFIED**。
- 问题一：`sequence_of()` 在 paint/layout helper 中反复 parse/store。
- 问题二：video segments、candidates、markers 未建立 visible index；全量 paint。
- 问题三：非线性 waveform 每 paint 遍历所有 segments并 concatenate。
- 问题四：speaker metrics reindex 对每 speaker 扫全部 cues；`_text_layout_cache` 未用于 cue text paint。

### 当前规模基准

合成基准为 1600×520、5 分钟 visible window、waveform off、thumbnail off，排除 mpv、完整 Studio refresh和真人 input。**MEASURED**。

| Fixture | set_project | median paint | visible cues | 判断 |
|---|---:|---:|---:|---|
| 10 min / 60 cues | 0.26 ms | 5.14 ms | 30 | cue canvas健康 |
| 1 h / 360 cues | 0.42 ms | 5.03 ms | 30 | 健康 |
| 3 h / 1,080 cues | 0.78 ms | 4.82 ms | 30 | 健康 |
| 6 h / 2,160 cues | 1.31 ms | 4.97 ms | 30 | 健康 |
| 6 h / 10,000 cues | 16.63 ms | 11.93 ms | 139–140 | isolated canvas仍可用 |
| 6 h / 50,000 cues | 52.90 ms | 46.38 ms | 695 | 越过交互预算 |
| 6 h / 2,160 cues + 各 360 segments/candidates/markers | 76.31 ms | 136.60 ms | 30 | clip-heavy 已明显卡 |
| 6 h / 2,160 cues + 各 2,160 segments/candidates/markers | 586.91 ms | 967.03 ms | 30 | 不可交互 |

这说明“全部换时间线框架”不是 P0：普通 subtitle-only 的 6 小时/数千 cues 已受益于 visible index。P0 是 EditSequence read path 与 clip/candidate/marker indexing。当前保守适用范围：

- 典型 10 min、1 h、3 h、6 h字幕工程，约 6 cues/min、少量 cuts：**MEASURED suitable in isolated canvas**；完整 Studio 仍受其它 hot path 影响。
- 6 h / 10k cues：isolated paint 可维持约 12 ms，**MEASURED**；频繁 full reindex/refresh的真实编辑上限 **NOT VERIFIED**。
- clip-heavy 工程：各 360 个 segment/candidate/marker 已到约 137 ms；在当前实现中把每类控制在约 100 以内才可能接近 50 ms，属于线性趋势外推，**INFERRED**，不是验收值。

### 技术选择

| 方案 | 性能潜力 | 迁移成本（估算） | 结论 |
|---|---|---:|---|
| 继续 custom QWidget/QPainter + immutable sequence + visible indices + text cache | 高，足以覆盖正常字幕/剪辑量 | 2–4 engineer-weeks | **先做；P7.1/P7.2**。INFERRED |
| QGraphicsView/QGraphicsScene | item indexing方便，但大量 item/scene invalidation/Qt overhead 未必优于当前 canvas | 6–10 engineer-weeks | 不建议作为默认迁移。INFERRED |
| 更完整的 virtualized custom canvas | 最高可控性，保留现有交互模型 | 4–8 engineer-weeks | clip-heavy 路径推荐。INFERRED |
| Qt Quick/QML SceneGraph timeline | GPU composition与动画更强；文本编辑/复杂命令桥接成本高 | 8–16 engineer-weeks（只迁 timeline/canvas） | 在视频 compositor 稳定后按热点迁移。INFERRED |

---

## 9. mpv Architecture

### 当前方案的价值

- `mpv --wid` 提供成熟、稳定、硬件加速的视频播放；一个持久 mpv child 避免每次 seek/open重启。**SOURCE VERIFIED**。
- Native libass 在 mpv 平面内，是普通字幕预览的低延迟正确路线。**SOURCE VERIFIED**。
- overlay ID 0/1 解决了 Windows native child plane 上 Qt alien child 无法可靠覆盖的问题，并保持单一 mpv合成截图证据。**SOURCE VERIFIED + FORMAL HEADED VERIFIED**。

### 当前方案的代价

- UI thread 同步 named-pipe round-trip，且 polling而非事件订阅。
- 每次 overlay 都有 QImage conversion、alpha mask、crop、Python bytes、raw disk write、JSON IPC；存在 CPU copy、内存 copy、文件系统延迟和 DPR/geometry双重映射。
- Transform 与 Advanced 来自 Qt/Remotion，Native 来自 libass；三者没有同一 glyph raster/metrics，导致 geometry难以精确。
- `overlay-add` 的 raw bitmap适合低频 still/selection overlay，不适合持续 60 fps。

### 60 fps 判断

`Remotion → PNG/BGRA → Python → mpv overlay` **不适合实时 60 fps**。当前一帧约 2.2 s，离 16.7 ms预算相差约两个数量级；即使把 Remotion render降到 16 ms，UI-thread crop/write/IPC和磁盘双缓冲仍是不必要的 frame latency。**MEASURED + SOURCE VERIFIED**。

### 最终架构建议

1. **短期**：保留 `mpv --wid` 和 libass；mpv actor thread + property observation；overlay只用于低频 Transform/still；motion preview 使用 Studio轻量 renderer。  
2. **中期推荐**：用 **libmpv render API** 把视频帧送进 Qt Quick SceneGraph / OpenGL 或窄 C++ render item，使 video、Advanced、Transform 处于一个 GPU composition graph；不再跨 native HWND plane。  
3. **Advanced live**：实现可复用的 GPU effect primitives（gradient/stroke/background/mask/basic motion）在同一 SceneGraph；复杂/少见效果由 persistent Chromium/Remotion worker产生 fidelity still，不承担逐帧互动。  
4. **Export**：继续 Remotion + FFmpeg，保证与现有 StyleRecipe/renderer语义一致。  

Qt Quick texture/libmpv集成的复杂度明显低于自研 DirectComposition/Direct3D compositor；DirectComposition/shared texture可作为后续 C++ acceleration，不应成为第一阶段。WebView/透明 Chromium 直接压在 `--wid` 上仍会遇到 native surface stacking、输入和 capture问题，不能只因 Remotion是 React 就选它。**INFERRED**。

---

## 10. Advanced Renderer Architecture

### 当前执行模型

`AdvancedPreviewCache.render_snapshot()` 在 cache miss 时写 props JSON，执行：

```text
remotion.cmd still src/index.ts SubtitleOverlay preview.png
  -> cmd.exe
     -> node.exe / Remotion bundle
        -> Chrome initialization
           -> renderStill
              -> PNG on disk
                 -> Python QPixmap/QImage
                    -> raw BGRA file
                       -> mpv overlay-add
```

`advanced_preview.py:252-303` 每个 request 都创建 temp directory、props 和 CLI；没有 renderer daemon。当前 disk cache 默认 2 GiB，memory LRU 24 frames，可以消除 exact-key重放，但任何 style hash、motion frame或 A/B/C variant 变化都是新 render。**SOURCE VERIFIED**。

### 当前性能与目标差距

- 单个 forced still：2.19–2.36 s；目标普通 style property <100 ms，差 22× 以上。**MEASURED**。
- 3 张 AI cards：6.56–6.59 s；目标 <2 s，至少差 3.3×。**MEASURED**。
- 7 motion frames：15.34 s；目标 motion <300 ms 启播，差约 50×。**MEASURED**。

### 三种路线

| 方案 | 预期 latency | 内存 | 稳定性/复杂度 | 适用性 |
|---|---|---:|---|---|
| A. Persistent Node + Chrome render worker | warm still 目标 200–800 ms；批量三卡 <2 s | 0.5–1.5 GiB | 中；需 request queue、browser crash restart、font/bundle cache | 近期 fidelity card / still 的推荐底座。INFERRED |
| B. Long-lived Remotion renderer daemon，支持 batch/frame sequence | warm frame 目标 100–400 ms；连续帧可 batch | 1–3 GiB | 中高；需 daemon protocol、backpressure、cache/version、GPU reset recovery | Export预热和高保真 motion proof；仍不保证 60 fps live。INFERRED |
| C. Studio live preview 使用 Qt Quick/GPU lightweight renderer；Remotion只做 fidelity still + Export | property <100 ms；motion <300 ms 启播 | 0.2–1 GiB live + daemon按模式 | 初期实现 compiler parity 成本较高，但交互最稳定 | **最终推荐**。INFERRED |

明确推荐是 **C + A**：StyleRecipe先编译到一个受支持的 LiveVisualGraph，由 Qt Quick/SceneGraph实时画 gradient、multi-stroke、panel、mask和常用 motion；同时常驻一个 Node/Chrome worker异步生成高保真校验帧。Export仍由 Remotion编译器负责。这样 Preview latency 不再决定产品能否交互，Remotion也不被丢弃。**INFERRED**。

验收目标：

- solid/fill/stroke/position属性首帧反馈 <50 ms，稳定完成 <100 ms；
- motion click 后 <100 ms 有状态反馈，<300 ms 开始播放；
- 3 张 640×240 AI cards cold <4 s、warm <2 s；
- renderer worker crash 后 1 次自动重启并保留 UI 可取消/重试；
- 任何 >150 ms 操作有进度、可取消、不会阻塞 Qt event loop。

---

## 11. FFmpeg / Process Spawn Inventory

### 当前 production inventory

| Owner / process | Frequency | Blocking caller? | Hidden? | Persistent? | 当前 startup cost / 证据 | Replacement plan |
|---|---|---|---|---|---|---|
| Studio `mpv.exe` | 每个 Studio media session 1 次 | start/load/IPC caller可阻塞 | yes | **yes** | 本轮 mpv ready 604.9 ms | 保留进程；改 actor thread + observe properties |
| `ffprobe.exe` ingest | media import / relink | worker thread | yes | no | warm metadata约 54–72 ms；本轮 import 2 proc 含 probe/thumbnail | 保留 one-shot；统一 MediaService并 cache |
| `ffprobe` duration/audio probes | ASR/cache/export | 当前调用点多为 worker/task，部分同步 stage | yes | no | 本轮未逐项独立 profile | 合并 probe result到统一 media metadata cache |
| FFmpeg waveform | 每媒体 cache miss 1 次 | worker | yes | no | 当前 2h FLV 约 4.27 s ready；另一 matrix约 7 s child lifetime | 保留异步；可选常驻 decode service/共享 PCM |
| FFmpeg thumbnail | visible missing thumbnail | background thread | yes | no | 本轮 P7 1 次 | 请求 coalesce + visible index + shared decode/proxy |
| FFmpeg project cover | 首次缺 cover | 当前 helper同步；应只在 background | yes | no | timeout 20 s，当前 open不应触发 | 移入低优先级 cache worker |
| FFmpeg re-ASR clip | 每次 local re-ASR | worker | yes | no | 本轮未 profile | 共享 PCM，避免重复 decode/process start |
| FFmpeg export/composite | 每 render job | render worker | yes | no | 本轮未 profile | 保留；render queue长期 worker |
| FFmpeg capability/version/muxer/encoder/hwaccel | capability cache miss 4+ 次 | scan thread | yes | no | 本轮 8 capability processes | 安装时生成 manifest；app启动只读 cache |
| FFmpeg functional encoder probes | capability cache miss，逐 candidate | scan thread | yes | no | 本轮 9 processes；部分约 250 ms | 设置页显式 refresh或 idle低优先级 batch |
| `nvidia-smi` | startup capability / CUDA decision | 多处 `subprocess.run`；所在 thread取决于 caller | yes | no | capability matrix当前包含；单次约几十 ms | process-lifetime HardwareService snapshot |
| `remotion.cmd -> cmd.exe -> node/Chrome` | 每 Advanced cache miss / frame / AI card | preview worker，但 completion高延迟 | yes in wrapper | no | 11 current headed still calls；单帧约 2.2 s | persistent renderer worker/daemon |
| `agy.EXE -> conhost.exe` | CLI validate/version/models/request/login | AI worker；poll等待 | direct child hidden | no | current validate 30.3 s、request 150.2 s | persistent Provider Service或 direct API |
| `grok.exe -> conhost.exe` | Grok CLI request/login | 同上 | direct child hidden | no | 本轮未实际调用 | 同上 |
| `taskkill.exe` | timeout/cancel process tree | timeout path | hidden by process helper | no | 本轮 Antigravity timeout后 1 次 | Service管理 job/process group；仍保留 hard kill兜底 |
| `.venv-moss\python.exe` | 每 MOSS single/chunk group；batch可复用一次 model load | pipeline worker等待 | yes | no | 当前实现 180 s chunks、最多 1–2 GPU workers；本轮未跑 | 常驻 ASR worker + chunk queue |
| `.venv-firered-llm\python.exe` | optional dispute/review | pipeline worker等待 | yes | no | timeout可到 60 min；本轮未跑 | 按模型常驻 worker或明确 remote service |
| role environment `python.exe` probe | preflight/repair | background或task gate | yes | no | 本轮启动线程/进程有重叠 | versioned environment health cache |
| `powershell.exe` | model install/environment repair/update | dialog worker | Windows bridge hidden | no | 本轮未运行 | 保留；严格只在用户触发的 maintenance job |

**SOURCE VERIFIED**；明确数值另标 **MEASURED**。

### AI CMD/helper 的当前事实

当前配置的 AI Design 不通过 `.cmd` shim；实际 direct command 是：

```text
C:\Users\12\AppData\Local\agy\bin\agy.EXE
  -p <2470-char prompt>
  --output-format json
  --disable-slash-commands
  --model gemini-3.7-flash-high
```

process wrapper 对 direct child 设置 `CREATE_NO_WINDOW=0x08000000`，本轮捕获到每个 `agy.EXE` 的 `conhost.exe` descendant，但 `visible_windows=[]`；timeout 后启动 `taskkill /PID ... /T /F`。**MEASURED + SOURCE VERIFIED**。

因此：

- “当前代码 creationflags 已设置”是真的；
- “真人一定不会看到窗口”没有被证明；
- “本轮真实 request 出现可见 CMD”也没有发生。

最可能需要下一轮由真人路径携带 10 ms window telemetry，记录 HWND title/class/owner/PID，再把它与 child process log关联。登录命令、旧版本、CLI自身 console attach或外层启动器都不能在缺证据时指定为根因。**NOT VERIFIED**。

---

## 12. ASR Performance Architecture

### 当前配置与实际 stage graph

当前 `2byteasr_settings.json`：`primary_asr_backend=sensevoice`、`qwen_asr_backend=off`、`firered_asr_backend=off`、AI grouping走 Antigravity CLI；parallel CPU/VAD和GPU开关仍存在，但当前 backend组合不会使用 dual heavy GPU parallel path。**SOURCE VERIFIED**。

```text
PipelineWorker / service.run_media_queue
  -> environment preflight + cache cleanup
  -> whole-media FFmpeg decode to shared 16 kHz float32 + disk mmap/cache
  -> VAD (FireRedVAD if installed, otherwise lightweight VAD)
  -> SenseVoice primary
       -> build VAD chunks
       -> for each chunk serially:
            write temporary WAV
            model.generate(batch_size_s=60)
            append text
  -> build normalized primary segments
  -> review/timeline stages skipped in current config
  -> optional cloud polish
  -> AI grouping (currently same slow CLI transport)
  -> final timing + transactional output + Studio project commit
```

**SOURCE VERIFIED**。Studio project recognition会 `begin_local_asr_session(persistent=True)`，`_SESSION_FUNASR_MODELS` 可保留 SenseVoice/FunASR model；普通 queue在结束时释放。模型 warm-reuse基础已存在，值得保留。**SOURCE VERIFIED**。

### 已有并行点

- MOSS + FireRedVAD 可通过 `run_parallel_stages()` 并发。**SOURCE VERIFIED**。
- MOSS 以 180 s chunk、20 s overlap切分，可在显存足够时 2 个 external GPU worker。**SOURCE VERIFIED**。
- FireRed + Qwen local dual GPU并行代码存在，但因已观察到 concurrent model load/meta tensor失败，当前 known-risk组合主动改串行。**SOURCE VERIFIED**。
- Qwen API batches使用 thread pool；本地 Qwen按 batch size 处理 chunks。**SOURCE VERIFIED**。

### 性能债务

1. 整个音频 decode完成后才进入 VAD/ASR，是 bulk barrier；2 小时媒体无法 decode→VAD→ASR overlap。**SOURCE VERIFIED**。
2. 当前 SenseVoice按 chunk逐个写临时 WAV、逐个 `generate`，没有 bounded producer/consumer和跨 chunk batch。**SOURCE VERIFIED**。
3. 多数 stage以“全部完成后下一阶段”组织，UI得到 stage event，不得到稳定的 incremental cue deltas。**SOURCE VERIFIED**。
4. MOSS external worker和模型冷启动可复用程度有限；短媒体/单任务仍付 process/model cost。**SOURCE VERIFIED**。
5. current AI polish/grouping可在 ASR完成后再等待 150 s CLI timeout，抵消本地 ASR提速。**MEASURED + SOURCE VERIFIED**。
6. 本轮没有完整 ASR flame/GPU timeline，因此不能断言当前主瓶颈是 model、decode还是 chunk scheduling。**NOT VERIFIED**。

### 推荐流水线

```text
MediaService (one probe)
  -> FFmpeg decode thread -> bounded PCM ring buffer + disk-cache writer
       -> streaming/light VAD -> SpeechChunk queue
            -> GPU ASR worker (single model owner, dynamic batch)
                 -> CPU normalization/postprocess pool
                      -> optional alignment/review queues
                           -> incremental immutable CueDelta stream
                                -> UI coalesced commit every 50–100 ms
  -> final global reconciliation / diarization stitch / transactional save
```

设计原则：

- GPU model只由一个 worker owner，避免多个 GUI/Python thread并发 materialize同一模型；按 VRAM动态 batch。
- Decode、VAD、GPU inference、CPU postprocess overlap；队列有 backpressure和 cancellation。
- 对 SenseVoice等局部模型立即输出 provisional cues；MOSS speaker stitching仍以 180 s overlap chunk做全局一致性，不能牺牲 diarization正确性换伪 streaming。
- analysis transcript可快速低延迟；final pass复用 PCM/VAD/primary cache和 warm model。
- UI只消费 CueDelta，不让 worker直接 mutate Qt model。

当前 cold/warm RTF、GPU utilization、model load时间、decode overlap收益必须在 P7.2 真实 10 min / 1 h / 2 h / 6 h样本上 profile后再定 batch和worker数。**NOT VERIFIED**。

---

## 13. Cache Architecture

### 当前缓存

| Cache | Key / invalidation | Memory/Disk | 当前判断 |
|---|---|---|---|
| ASR media/stages | absolute path、size、mtime + stage/model/runtime signatures | disk JSON + `audio_16k.npy` | 细粒度 stage signature较好；14日 cleanup分散在 ASR startup。SOURCE VERIFIED |
| Waveform | path + size + mtime hash；metadata校验；LOD pyramid | disk + mmap/read window | 设计良好，current warm hit 1.2 ms。SOURCE VERIFIED + MEASURED |
| Thumbnail | normalized path/time-derived key，JPEG disk + memory map | memory/disk | lazy设计正确，但 clip paint未完全 virtualize。SOURCE VERIFIED |
| Advanced frames | VisualCueSnapshot/style/motion/resolution/fps hash | 24 QPixmap memory LRU + 2 GiB PNG disk LRU | exact hit有效；one-shot miss太贵。SOURCE VERIFIED |
| Provider status | provider+executable，TTL 8 min | memory | 避免重复 health，但一次 timeout会缓存 degraded状态；不是 service health。SOURCE VERIFIED |
| Project state | autosave/backup/preview/export子目录 | disk | recovery基础可保留；与全局 cache manager分离。SOURCE VERIFIED |
| Font | 部分 process-local lists / popup state | memory，分散 | invalidation和owner不统一。SOURCE VERIFIED |
| AI analysis / style preview | project metadata、recipe/frame caches各自实现 | mixed | key、budget、取消和 observability不统一。SOURCE VERIFIED |

### 建议统一 `CacheManager`

统一 identity：

```text
CacheKey = {
  namespace, schema_version,
  source: {canonical_path, size, mtime_ns, optional fingerprint},
  model: {provider, model_id, model_revision, weights_hash},
  settings_hash,
  renderer_version,
  visual: {dpi, resolution, fps, style_recipe_hash, font_fingerprint},
  range: {source_in, source_out, lod}
}
```

层级与预算：

- L0 in-flight registry：相同 key只允许一个 producer，其他 caller订阅结果；支持 latest-only cancellation。
- L1 memory LRU：pixmap、font metadata、recent waveform windows、media metadata；按 byte不是按 item计数。
- L2 disk LRU：waveform、thumbnail、Advanced、ASR；统一 size/age/pin policy和 atomic staging。
- L3 project-pinned assets：与 project package同生命周期，不被全局清理误删。
- invalidation由 schema/model/settings/font/DPI/mtime变化决定，不由页面手工 `clear()` 猜测。
- Cache telemetry提供 hit/miss/generate/wait/bytes/eviction，进入 performance report。

不建议把所有 payload硬塞一个数据库；统一的是 identity、budget、in-flight和 telemetry，waveform mmap/PNG/JSON仍可用各自最适合的格式。**INFERRED**。

---

## 14. AI Provider Architecture

### 当前 abstraction

`AIProvider` 目前提供 `validate`、`complete`、`structured_complete`；transport为 OpenAI-compatible HTTP、Antigravity CLI、Grok CLI。HTTP路径直接调用 adapter；CLI路径把 messages合成一个 prompt、spawn process、每 100 ms poll、退出后一次性读 stdout/stderr。**SOURCE VERIFIED**。

当前缺口：

- 没有一等 `stream()`；UI无法逐 token/progress反馈。
- cancellation只是 caller提供的 polling callback；没有 request handle、deadline budget或 cancel acknowledgment。
- retry/backoff/health circuit在 call site分散；AI Style schema-invalid可再做一次完整 150 s请求。
- 没有统一 capability manifest：chat、vision、structured output、reasoning、image、tool calling、streaming、max context、JSON schema支持不能协商。
- 没有统一 token/latency/queue/usage telemetry。
- CLI auth check本身可等待 30 s；request开始前没有 cheap、可信的 session health。
- prompt作为命令行参数，不适合超大/敏感 payload，也受 command-line长度和process inspection影响。

### 当前真实失败

| Step | Process chain | Result |
|---|---|---|
| version | `agy.EXE --version -> conhost.exe` | 约 0.16 s，成功 |
| auth/models | `agy.EXE models -> conhost.exe` | 30.13 s后失败；ProviderStatus available=true, authenticated=false |
| design | `agy.EXE -p <2470 chars> ... -> conhost.exe` | 150.19 s后 returncode=1 / timeout，local fallback |
| cleanup | `taskkill.exe /PID ... /T /F` | process tree终止 |

**MEASURED**。

### 推荐服务边界

```text
Studio / Recognition / Clip Assistant
  -> AIClient (async request handle)
       -> local Persistent Provider Service
            ├─ OAuth/session vault + health state
            ├─ queue / priority / cancellation / deadline / retry / circuit breaker
            ├─ capability registry + model discovery
            ├─ streaming normalized events
            ├─ usage / latency / error telemetry
            └─ transport adapters
                 ├─ Direct HTTP Responses/Chat/OpenAI-compatible
                 ├─ Antigravity persistent CLI/bridge worker
                 ├─ Grok OAuth persistent worker
                 └─ future local model service
```

统一接口至少包含：

```text
health(provider) -> installed/authenticated/models/latency/last_error
capabilities(model) -> chat/vision/structured/reasoning/image/tools/stream
request(messages, schema, modality, deadline, priority) -> RequestHandle
RequestHandle.events -> queued/started/delta/usage/completed/error/fallback
RequestHandle.cancel()
```

选择规则：有用户 API key 时优先 direct HTTP；OAuth subscription CLI 若必须使用，应封装在常驻 service/bridge中并复用 session，不让 Studio按请求 spawn。CLI仍可作为 adapter，不应成为产品级 orchestration。**INFERRED**。

验收：点击 50 ms内出现 loading；health check <2 s或立即返回缓存状态并后台刷新；stream首事件 <1 s（provider允许时）；cancel <500 ms；timeout后没有 orphan/visible helper；所有 fallback明确标注，不冒充 AI生成成功。

---

## 15. AI Style Architecture

### 当前链路

```text
creative instruction + cue text + available fonts
  -> provider JSON (A/B/C)
     -> schema/local validation
        -> StyleRecipe / VisualStyleRecipe
           -> route_recipe(native or remotion)
              -> Native/libass or Advanced Remotion
                 -> preview card / Studio overlay
```

Prompt已经要求三套明显不同设计，并包含 font/fill/strokes/background/texture/mask/decorations/layout/emphasis/motion/ASS primitives；问题不能只归咎于 prompt。**SOURCE VERIFIED**。

### “设计仍像换字体/换 fill/简单 motion”的限制权重

下列是架构诊断权重，不是统计学测量，总计 100%：

| 限制 | 权重 | 原因 |
|---|---:|---|
| Preview latency | 25% | 三卡 6.56 s、motion 15.34 s，用户无法快速迭代和比较 |
| UI binding / dual source of truth | 20% | `SubtitleStyle` 与 `StyleRecipe`字段可分叉；最新 stroke回归是直接例证 |
| Renderer capability / live parity | 20% | Native能力有限；Advanced虽丰富但只能 one-shot still，不能成为 live design surface |
| Schema / design graph expressiveness | 15% | 字段很多但仍是松散 dict，缺 layer graph、constraints、semantic groups和可查询 capability |
| Prompt / context | 10% | 缺视频帧、品牌/节目风格、周边色彩、字幕场景语义时，模型只能凭文字泛化 |
| Validation / repair | 10% | 主要防非法输出和强制差异；失败时可能再等一轮，且可把细节压回 allowlist |

**INFERRED**，由当前 schema、renderer、binding和本轮 latency共同推导。

### AI Style V3

```text
DesignContext
  {video frame/scene palette, cue semantics, speaker role, brand/profile,
   legibility constraints, available fonts, renderer capabilities}
  -> AI DesignPlan (intent + semantic variants)
  -> canonical versioned VisualDesignGraph
       ├─ LayerGraph: text fills, N strokes, shadows, panels, decorations, masks
       ├─ LayoutConstraints: anchor, safe area, max width, optical alignment
       ├─ MotionTimeline: entrance/hold/exit/keyframes/easing/stagger
       └─ TokenBindings: color/type/spacing/profile variables
  -> deterministic compilers
       ├─ Native/libass subset
       ├─ Studio Live GPU renderer
       └─ Remotion Export renderer
  -> Capability/Parity Report + visual diff
```

关键要求：

- 一个 canonical VisualDesignGraph；`SubtitleStyle`只作为 compiled native view，不再与 recipe双向各自为真。
- Provider返回语义设计，不返回 executable renderer code；本地 compiler/validator决定可执行性。
- 三卡先由 live renderer <2 s呈现，再异步替换为 fidelity still；用户能锁定某个 variant局部再生。
- 将当前视频 frame或 palette作为 vision/context输入，但只有 capability manifest说明支持 vision时启用。
- AI Apply产生一个可审计 `StateDelta`，列出 font/fill/stroke/background/motion/layout变化；Undo为单 transaction。
- 每个 compiler都有 snapshot/pixel parity测试，避免 UI显示、Studio live和Export三套事实。

---

## 16. Gradient + Stroke Root Cause

### Exact source reason

1. UI controls正确写入 `SubtitleStyle.outline_color` 和 `outline_width`（`studio_style_controller.py:1846-1876`）。**SOURCE VERIFIED**。
2. 当前 Gradient已让该 cue进入 Advanced/Remotion recipe。`_apply_style()` 的 `preserve_advanced` 分支（`2078-2148`）更新 typography、layout、motion和 `recipe.colors["fill"]`，**没有把 controls中的 `preset.outline_color / outline_width / shadow / outline2` 同步到 `recipe.outline` 或 `recipe.outline.layers`**。**SOURCE VERIFIED**。
3. `build_visual_cue_snapshot()` 在存在 recipe时优先读取 `recipe.outline.layers/color/width`（`visual_snapshot.py:130-150`），而不是刚更新的 `SubtitleStyle`。**SOURCE VERIFIED**。
4. 当前 P7 action callback实际得到：`SubtitleStyle = #FFFFFFFF / 20.0 px`，`StyleRecipe = #000000 / 3.0 px / shadow 1.0`，`binding_mismatch=true`。**MEASURED**。
5. Remotion `TrustedSubtitle.tsx:145-146` 确实先画 transparent-fill stroke spans（z-index 1），再画 gradient fill（z-index 2）。它画的是 stale recipe的 3 px黑描边，不是用户设定的 20 px白描边；在画面上会像“描边消失”。**SOURCE VERIFIED + FORMAL HEADED VERIFIED**。

**根因结论**：主因是 Advanced-preserve style binding遗漏造成的双事实源分叉，不是 Gradient CSS本身无法与 stroke共存。

### CSS secondary risk

Gradient fill span位于 stroke span上方，会覆盖 stroke向内的一半；外侧仍应可见。多 span的 absolute `inset:0`、line box overflow、background-clip、glyph baseline和透明 fill在不同 Chrome/font组合仍需 pixel test，但它们不是当前 `20 px白 → 3 px黑`事实差异的来源。**SOURCE VERIFIED + INFERRED**。

### Recommended fix（本轮未实施）

- Canonical：Advanced recipe是当前 visual state；control change必须更新 `recipe.outline.layers`、color、width、shadow及第二描边，然后从它编译 `SubtitleStyle`。
- 最小修复也必须在 `preserve_advanced`分支同步所有 outline字段，并保证 layer顺序按 outer→inner稳定。
- Renderer span给足 stroke overflow/padding，明确定义 `paintOrder`、z-index与透明 fill；不要依赖 inherited color。

### Required tests

1. Unit：solid→gradient→stroke #FFFFFF/20，recipe、snapshot、compiled native style完全一致。
2. Unit：gradient状态下 stroke1/stroke2/shadow修改、Undo/Redo、scope current/selected/all。
3. Renderer pixel：透明背景上采样 glyph外缘，验证至少期望宽度的白色 outer ring；不能只比较 JSON。
4. Headed mpv composite：100/125/150/200% DPI、1080p/1440p、多字体、多行、中文/Latin。
5. Export parity：Studio live/fidelity still/Remotion export同一 `VisualCueSnapshot` hash与视觉差异阈值。

当前问题 **SOURCE VERIFIED + MEASURED + FORMAL HEADED VERIFIED**；修复效果 **NOT VERIFIED**。

---

## 17. Transform Geometry Recommendation

### 当前问题的 exact source

- 默认 Transform box内部填充不是偶发现象：`_draw_transform_visual()` 明确创建 accent color、`alpha=24`，并在 rounded rect上 `setBrush(fill)`（`studio_ui.py:2834-2854`）。**SOURCE VERIFIED**。本轮 mpv composite也看到半透明色块遮住字幕。**FORMAL HEADED VERIFIED**。
- `_rendered_text_rect()` 自称“Conservative Qt approximation of the libass-rendered text block”，使用 Qt `QTextLayout/QFontMetricsF`、固定 `ASS_VISIBLE_EM_FACTOR=0.80`、对称 stroke/shadow outset（`2946-3000`）。它不是 libass/Remotion真实 glyph raster bounds。**SOURCE VERIFIED**。
- ASS anchor/alignment、font ascender/descender/baseline、fallback glyph、stroke、非对称 shadow、background、multi-line wrapping与 Advanced CSS line box都会让 visual center偏离 Qt近似矩形中心。**SOURCE VERIFIED + INFERRED**。
- Gradient/Transform current mpv composite中，Advanced cyan字和 Transform proxy/box位于不同垂直位置，说明 renderer与interaction geometry尚未统一。**FORMAL HEADED VERIFIED**。

### Layout Bounds 与 Visual Pixel Bounds

- **Authoritative transform semantics** 应跟 **Layout Bounds + ASS anchor/baseline**：position、alignment、wrap width、scale和rotation需要稳定，不应因文字从“口”变成“j”、动画闪烁或某一帧 shadow变化而跳动。
- **用户看到的 selection outline** 应跟 **Visual Pixel Bounds**：边框要包住真实 glyph/stroke/shadow/panel，而不是一个明显偏心的估算 line box。
- 如果 UI只能选一个矩形来画，选择 **Visual Pixel Bounds**；但 center anchor仍表示 layout/ASS anchor，而不是把 project position改成 pixel bbox中心。**INFERRED**。

### 推荐 contract

```text
RendererMetrics {
  layout_bounds_playres,
  glyph_bounds_playres,
  visual_bounds_playres,   # glyph + strokes + shadow + background
  baseline,
  anchor_point,
  alignment,
  snapshot_hash
}
```

Native/libass通过实际 ASS raster或 renderer metrics产生；Live GPU/Remotion使用同一 VisualCueSnapshot并返回对应 bounds。Transform interaction以 layout bounds处理 scale/anchor，以 visual bounds画外框。两者通过 play-res → content rect → DPR 的单一 `SubtitleCoordinateMapper`映射。

### 交互视觉

- 默认：内部完全透明；只画外框、8 handles、center anchor。
- 只有文字处于 active text selection/inline edit时，允许对**文字选择区域**轻微 fill，不能填满整个 transform box。
- box外增加非视觉 hit slop，handles视觉 9–11 px、hit 16 px的现有思路可保留。
- optical center只影响显示辅助线，不偷偷修改 ASS position；提供“按视觉中心对齐”显式命令。

### Required tests

- 9 种 ASS alignment、多行、中文+Latin descender、fallback font、20 px stroke、二层 stroke、非对称 shadow、panel background。
- 100–200% DPI、不同 aspect ratio、letterbox、旋转/非等比 scale。
- Native、Live Advanced、Remotion export对同一 snapshot的 anchor/bounds截图对比。
- Drag/resize后 center anchor稳定，Undo/Redo不漂移；motion帧间 box不抖。

推荐未实施，故结果 **NOT VERIFIED**。

---

## 18. UX Hierarchy Audit

本节只审查当前 product hierarchy；截图结论来自本轮重新启动的 headed runtime，而不是旧报告。截图能证明可见状态，不等同于真人完成任务。**FORMAL HEADED VERIFIED**。

| Surface | 应当成为 Primary | Secondary / Tertiary | 当前层级问题 | 建议 |
|---|---|---|---|---|
| Home | 选择媒体、继续最近项目、开始识别 | Studio、模型/术语准备；装饰内容为 tertiary | 主 CTA可辨认，但大面积留白、弱对比说明和装饰卡让“下一步”不够集中 | 用“最近项目 + 拖入媒体 + 当前运行条件”组成首屏；只保留一个 primary CTA |
| Project Library | 打开最近项目、新建/导入 | 搜索、排序、维护 | 空项目时是巨大空画布，缺恢复/导入路径的产品解释 | 空状态直接给三条可执行路径，并显示自动保存/恢复位置 |
| Studio | 播放、选 cue、改文、保存/导出 | 样式、Transform、Clip/Review；设置为 tertiary | 顶部、左右面板、底部 timeline同时高密度；多个按钮同权，状态反馈分散 | 固定“媒体—文本—时间—导出”主链；其余工具进入 contextual inspector或 command palette |
| Model Workshop | 看当前角色、安装/选择可用模型 | 诊断、路径与高级参数 | 结构最成熟，但信息量大，初级和专家动作混在一层 | 先显示 ready/not-ready与推荐动作；高级诊断折叠 |
| Clip Assistant | 分析当前范围、比较候选、送入 timeline | 阈值/模型配置 | 卡片可读，但候选与次级元数据视觉权重接近；等待、空结果、错误后的下一步不够统一 | 强化 rank/evidence/play-preview/apply四步，次要指标降权 |
| Style Inspector | 看到当前 scope、改一个属性、立即获得可信预览 | Preset、Advanced、批量应用 | 属性多、scope/dirty/apply关系弱；当 renderer延迟或 dual source分叉时，UI仍像已成功 | 明示 Live/Approx/Export parity状态；property group渐进披露；一次更改对应一次 transaction |
| AI Design | 生成、A/B/C比较、应用 | prompt/provider/debug | 纵向卡片狭窄且长，等待期间无 streaming/cancel；比较成本高 | 三列或 filmstrip并排比较，先出低成本 live draft，再换 fidelity render；支持取消和局部锁定 |
| Recognition sheet | 选择识别/分析方案并开始 | 语言、模型和高级参数 | 长模态框中控件近似同权；本轮显示 224 paint、69 layout、60 style/polish调用 | 以“快速/推荐/精细”三种任务结果为入口；展开后才显示模型细节 |
| Export | 选择输出目标并开始导出 | codec、兼容性、队列和日志 | 源码具备队列/导出路径，但本轮没有完成 fresh end-to-end视觉验收 | 将可交付物、兼容性风险和输出位置放在第一层；高级编码参数收起 |
| History / Term Library | 搜索、复用、纠错 | 批量维护 | 功能可读，但 chip、按钮和卡片大多等权 | 以搜索结果/异常项为主，维护动作进入行级菜单 |
| Smart Glossary | 查看 source/review状态并解决问题 | 规则、诊断 | source/review页面黑底、稀疏白板和大量死区，与主应用明显断裂；401页反而更清楚 | 并入同一 token/theme和页面骨架；错误态保留明确 next action |

各surface的状态层级也必须完整，而不是只设计“正常、有数据”的截图：

| Surface | Information hierarchy | Empty state | Loading state | Error state |
|---|---|---|---|---|
| Home | 最近项目/导入入口 > 当前运行条件 > 辅助导航 | 可拖入媒体、打开项目、查看支持格式 | shell先可交互，最近项目/模型状态后填充 | 给本地可继续的动作，不用整页阻断 |
| Project Library | recent/pinned > metadata > maintenance | 新建、导入、恢复自动保存三选一 | skeleton rows，不隐藏搜索/新建 | 指明损坏项目、缺媒体或权限，并提供relink/recover |
| Studio | canvas/文本/timeline > contextual tool > diagnostics | 无媒体时只保留导入/打开项目 | video/waveform/ASR分别显示ready，不用一个全局spinner | 保住可编辑状态；renderer/AI/媒体错误各自局部恢复 |
| Model Workshop | 当前role readiness > 推荐模型 > details | 解释此role为何需要模型 | download/hash/load分阶段、速度与剩余量 | 显示路径、hash、环境和retry/choose-local |
| Clip Assistant | ranked candidate > evidence/preview > settings | 解释所需素材/范围并给Analyze | 可取消，已有候选仍可试听 | 保留上次候选，区分无结果与provider失败 |
| Style Inspector | current scope/value > preview parity > advanced | 无cue时禁用并说明先选cue | preview pending/stale明确标识，编辑不阻塞 | 回滚失败transaction并暴露renderer fallback |
| AI Design | A/B/C visual comparison > delta > provider details | 给示例目标但不自动发请求 | 立即出现task、stream/progress、cancel | 认证/timeout/schema分别处理，local draft不能伪装成provider结果 |
| Recognition | outcome preset > language/model > advanced | 解释支持媒体及输出 | decode/VAD/ASR/review逐段、可后台化 | 已完成chunk可保留，给retry/fallback/model action |
| Export | deliverable/target > compatibility > encoder details | 无可导出轨道时指出缺什么 | queue/progress/ETA/log，可最小化 | 保留project与临时artifact，给retry/open-folder/copy-log |

上述目标状态是 **INFERRED**；当前截图只覆盖部分empty/error路径，完整loading/recovery flow **NOT VERIFIED**。

### Cross-surface findings

- **Hierarchy**：主应用缺一个稳定、跨页面一致的 primary action位置；顶部按钮、卡片、chip、面板标题都在竞争注意力。**FORMAL HEADED VERIFIED**。
- **State**：loading、queued、running、cancelled、recoverable error、fatal error、stale preview和unsaved change需要统一 component contract；目前不同模块各自表达。**SOURCE VERIFIED + FORMAL HEADED VERIFIED**。
- **Progressive disclosure**：Studio/style/recognition/model设置应按 task outcome分层，而不是直接暴露实现名词。**INFERRED**。
- **Capture caveat**：普通 Qt截图中的 native-video空洞是 `WA_NativeWindow`/mpv ownership的捕获限制；本轮 `PrintWindow + Qt overlay` composite才用于判断视频与字幕关系。**SOURCE VERIFIED + FORMAL HEADED VERIFIED**。
- **Acceptance gap**：以上没有真人鼠标/键盘完成流证据，ordinary-user discoverability仍为 **NOT VERIFIED**。

---

## 19. Design System V2

目标不是换一套颜色，而是让 task hierarchy、状态、密度、可访问性和性能成为可执行 contract。

### 19.1 Token architecture

```text
Foundation
  color / type / spacing / radius / border / elevation / motion / focus
Semantic
  surface.canvas / surface.panel / surface.raised
  text.primary / secondary / muted / inverse
  action.primary / secondary / quiet / danger
  state.ready / working / warning / error / stale / disabled
Component
  button / field / chip / card / inspector-row / modal / toast / timeline
Context
  compact-studio / relaxed-home / dark-video / accessibility-high-contrast
```

- Token由 `ThemeManager`一次解析为稳定 palette/QSS；业务 action不得拼接整段 `setStyleSheet()`。**INFERRED**。
- Semantic token负责 light/dark/high-contrast；组件不能硬编码颜色。Smart Glossary与主应用使用同一 token source。**INFERRED**。
- 视觉状态必须可从数据状态派生；不要依靠 widget上残留 dynamic property作为唯一事实。**INFERRED**。

### 19.2 Typography and density

- 建议 4 个层级足够：Display 28/34、Page 20/28、Body 14/20、Meta 12/16；按钮和字段使用 Body Medium，避免全局粗体。
- 采用 4 px基线，Studio默认 compact（行高 28–32、group gap 12），Home/Library relaxed（section gap 24–32）。
- 数字时间码、帧、百分比使用 tabular numerals；中英文 fallback font在启动时解析一次并缓存。
- Density是 context token，不是每个页面自己调整 margin；用户可在“紧凑/舒适”两档切换。

### 19.3 Surface and action hierarchy

- 每个 viewport最多一个 filled primary action；secondary用outline/neutral，tertiary用quiet/text，danger只用于不可逆动作。
- Inspector采用“section header → primary property → advanced disclosure”；卡片只用于可选择对象，不作为所有信息的默认容器。
- 视频画布、timeline和正文编辑区是一级工作表面；工具面板比工作表面低一层，不能用同样的 elevation/contrast。
- Modal只处理必须阻断的选择；AI等待、识别进度、导出队列应是可最小化的 task surface。

### 19.4 Unified state patterns

| State | 必备可见信息 | 必备动作 |
|---|---|---|
| Empty | 为什么为空、可导入什么、数据将存在哪里 | 一个 primary start action |
| Loading | 具体阶段、可否继续别的工作 | Cancel/后台化（如安全） |
| Stale preview | 哪个renderer、哪个snapshot、为何过期 | Refresh或切回Live |
| Recoverable error | 人话原因、已保留内容 | Retry、换provider/model、复制诊断 |
| Offline/unavailable | 本地仍能做什么 | Configure或Use local fallback |
| Unsaved/dirty | 变更scope与autosave状态 | Save/Revert当前transaction |
| Destructive | 精确对象、影响范围、恢复能力 | 明确confirm；默认保留recoverable path |

### 19.5 Accessibility and interaction

- 正文/关键控件至少 WCAG AA对比，focus ring不能只靠颜色；所有 icon-only按钮有可见 tooltip与accessible name。
- Keyboard contract：Space播放、J/K/L shuttle、Q/W ripple、T text、Esc返回、Ctrl+Z/Y；冲突由统一 command registry解决并显示在UI。
- Drag不得是唯一入口；Transform位置/尺寸/旋转均提供数值字段与reset。
- Motion遵循 reduced-motion；loading animation不占用 UI thread，hover反馈目标 <16 ms。

### 19.6 Performance is part of the system

- 禁止 action路径全局 repolish；token/theme变化才允许批量更新。
- Widget/component必须声明更新边界，列表使用 model/view + virtualization，昂贵预览异步且可取消。
- Interaction budget作为组件验收条件：hover/press <16 ms；简单命令首反馈 <50 ms；panel open <100 ms；普通project可操作 <800 ms；持续拖动/播放 p95 frame <16.7 ms。目标值为 **INFERRED**，当前达标情况见第5节。

Design System V2仅为审查建议，尚未实现，故 **NOT VERIFIED**。

---

## 20. Resource Budget and Performance Modes

当前机器有 RTX 5070 Ti 16 GB；本轮静止采样约 4.45 GB显存已用、GPU util 0%。这只能描述采样瞬间，不能代表Studio峰值。**MEASURED**。

### Recommended modes

| Budget | Balanced（默认） | Performance | Low-resource |
|---|---:|---:|---:|
| App RAM cache | 1–2 GB | 32 GB RAM机 4 GB；64 GB机 8 GB | 512 MB–1 GB |
| Disk cache | 10–20 GB，LRU + project pin | 30–50 GB，保留近期project proxy/waveform/frame | 5–10 GB |
| VRAM policy | 保留 min(4 GB, 25%) 给系统/NLE；renderer idle时回收 | 保留至少 4 GB；live renderer与mpv可常驻 | 仅mpv/native；Advanced按需启动 |
| ASR model | 当前任务期间warm；5–10 min idle后可卸载 | project期间warm | 每次任务后卸载 |
| Advanced renderer | preview task期间warm，2 min idle timeout | Studio session常驻 | one-shot/手动预览 |
| AI provider | capability cache + persistent service，任务可取消 | 常驻受控worker | 仅用户显式调用 |
| CPU workers | `min(8, logical-2)`，交互时降优先级 | `min(16, logical-2)` | `min(4, logical-2)` |
| Background work | pause on playback/drag | bounded并行 | 串行 |

预算必须由中央 `ResourceGovernor`执行：知道前台播放/拖动/识别/导出状态，给ASR、proxy、renderer、AI和cache分配并发与优先级。各模块自行 `QThread/subprocess` 无法防止总量过载。**INFERRED**。

### Explicit responsiveness budgets

| Event | Budget | Current evidence |
|---|---:|---|
| Hover/press visual | <16 ms | 未逐像素profile，**NOT VERIFIED** |
| Simple command first feedback | <50 ms | Razor/Undo/Redo sync约 16–23 ms；可达，但event lag约44 ms，**MEASURED** |
| Drag frame p95 | <16.7 ms（60 Hz）/ <33 ms最低线 | callback 15–19 ms，但lag约50–58 ms，未达稳定60 Hz，**MEASURED** |
| Panel open | <100 ms | Tab 2.7 ms；Recognition总 200 ms且大量style/polish，混合结果，**MEASURED** |
| Normal project usable | <800 ms | open sync 991 ms、total 1.39 s，未达，**MEASURED** |
| Cold shell interactive | <800 ms；非关键页后置 | sync 2.80 s、total 3.40 s，未达，**MEASURED** |
| AI low-fidelity first preview | <2 s | 三卡 6.56 s；provider错误约150 s，未达，**MEASURED** |
| Playback control | <50 ms | play/pause sync 107 ms，未达，**MEASURED** |

不要按“有多少空闲RAM就占多少”决定cache；同时运行Premiere/浏览器/游戏录制是此产品的现实环境。资源模式、实际占用和回收动作应在诊断页可见。建议结果 **NOT VERIFIED**。

---

## 21. Top 10 High-impact Product Additions

仅保留能明显缩短创作者从素材到可交付字幕/切片的功能，不列低影响装饰项。

| Rank | Addition | User value | Cost / dependency | Priority |
|---:|---|---|---|---|
| 1 | Instant-open + progressive media preparation | 先打开、先播放、先改已有字幕；waveform/proxy/scan在后台渐进完成 | 需要异步project hydration、proxy/cache manager、resource governor | P0 |
| 2 | Keyboard-first Review & Risk Queue | 把低置信度、重叠、过长、术语冲突、断句异常集中成可逐项确认的队列 | 依赖统一QA rules、command registry、transaction | P0 |
| 3 | Danmaku + transcript highlight evidence → timeline | 将弹幕峰值、关键词、声学能量和现有cue合成候选，直接试听并建立片段 | 依赖可扩展evidence schema和clip index；不要让AI成为唯一判断 | P0 |
| 4 | True live A/B Style Lab | 同一帧并排比较A/B/C，显示Native/Live/Export parity并一键应用/撤销 | 依赖canonical VisualDesignGraph和persistent live renderer | P0 |
| 5 | Incremental/resumable recognition | 边识别边出现cue；崩溃或取消后从chunk继续，而非整段重来 | 依赖chunk manifest、idempotent cache、partial commit | P0 |
| 6 | Project/game/series profiles | 保存术语、角色、字体、安全区、AI偏好、导出preset，下一期直接复用 | 依赖versioned profile schema和明确继承/override | P1 |
| 7 | Global search, replace and bulk QA fixes | 跨cue查找术语/说话人/样式/异常，并以可预览transaction批量修正 | 依赖稳定cue identity、index和bulk undo | P1 |
| 8 | Smart proxy/cache/preflight dashboard | 开工前说明codec、时长、空间、proxy、模型和预计限制；普通用户知道为何慢 | 依赖中央cache/resource lifecycle和可恢复任务队列 | P1 |
| 9 | NLE interoperability pack | FCPXML/OTIO/EDL/ASS与Premiere-friendly relink，让字幕、切片、markers进入现有剪辑流 | 依赖明确timebase/round-trip contract和fixture tests | P1 |
| 10 | Portable project package + version snapshots | 收集/重连媒体、术语、recipe、proxy manifest与自动保存版本，跨机交接和恢复 | 依赖content-addressed manifest、schema migration、空间预估 | P1 |

此优先级来自现有Creator workflow、当前架构与本轮runtime结果的综合判断，属于 **INFERRED**；没有用户研究/真人对照实验，市场价值 **NOT VERIFIED**。

---

## 22. Top 20 Technical Debts

| # | Priority | Debt / symptom | Exact root / evidence | Primary area | Risk and recommended direction |
|---:|---|---|---|---|---|
| 1 | P0 | 普通编辑也重建、验证并写回整个clip sequence | `sequence_of()`/`store()`在Razor/seek/preset trace高频出现；Razor `_int`转换 19,198次 | `studio_edit_sequence.py`, `studio_ui.py` | 复杂度随project膨胀；改为immutable indexed runtime + explicit delta transaction。**PROFILED** |
| 2 | P0 | UI thread同步mpv named-pipe IPC | `_send()`同步；open/seek/play/reconcile路径反复 property请求 | `studio_mpv.py`, canvas/page integration | 播放/拖动抖动；单独mpv actor，async command queue + observed-property state。**SOURCE VERIFIED + PROFILED** |
| 3 | P0 | 一个action fan-out到paint/layout/style/refresh storm | Recognition 224 paint/69 layout/60 style；多个full `changed`信号 | Studio widgets/controllers | 小改动放大；typed dirty flags、batched state transaction、更新边界。**PROFILED** |
| 4 | P0 | Advanced renderer是one-shot Node/Chrome job | gradient、三卡、motion帧分别启动/等待/写盘 | advanced preview/remotion bridge | 秒级预览；常驻renderer worker、memory transport、cancel/coalesce。**MEASURED** |
| 5 | P0 | AI provider每次依赖外部CLI进程和完整timeout | validate约30 s，design约150 s，`agy`/conhost/taskkill链 | AI provider adapter | 2–3分钟失败；persistent broker、capability cache、deadline/cancel、structured telemetry。**MEASURED** |
| 6 | P0 | `SubtitleStyle`与`StyleRecipe`双事实源 | Gradient后style为白20 px，recipe仍黑3 px | `studio_style_controller.py`, `visual_snapshot.py` | 用户看到错误结果；canonical graph单向compile。**SOURCE VERIFIED + MEASURED** |
| 7 | P0 | 冷启动 eager建页、enumerate资源并批量polish | shell sync 2.80 s；大量widget/style调用；startup有多组capability进程 | app shell/workspace/theme | 首次交互慢；最小shell、lazy route、异步preflight、稳定QSS。**PROFILED** |
| 8 | P0 | 核心Studio仍是巨型widget/module与隐式ownership | `studio_ui.py` 11,491行，page持有UI、mpv、workers、state协调 | Studio page/workspace | 修改耦合、难测；保留session contract，按state/controller/view/runtime service切分。**SOURCE VERIFIED** |
| 9 | P1 | Advanced overlay使用raw frame磁盘桥和多次转换 | compositor path含capture/convert/write/IPC且可落盘 | renderer bridge/compositor | 高I/O和UI thread压力；shared memory/GPU texture或有界RAM frame transport。**SOURCE VERIFIED** |
| 10 | P1 | clip/candidate/marker读取和绘制非虚拟化 | 2160×3对象时set 587 ms、paint 967 ms；sequence read 324–363 ms | timeline/canvas/model | 长项目失效；viewport index、LOD、incremental model、paint batch。**MEASURED** |
| 11 | P1 | capability检测造成短进程风暴 | cold shell出现8类capability与9个encoder相关进程能力路径 | startup/provider/export | 启动抖动、窗口风险；一次后台broker + TTL cache。**PROFILED** |
| 12 | P1 | project open同步hydrate并与IPC/process重叠 | open sync 991 ms、total 1.39 s、17 IPC | project/session/workspace | 阻塞首用；两阶段open，先schema/timeline shell，媒体资产渐进ready。**MEASURED** |
| 13 | P1 | ASR前置whole-audio decode、per-chunk temp WAV和串行barrier | VAD后SenseVoice逐chunk临时文件；MOSS虽支持并行但路径不统一 | `asr.py`, worker/service | 长音频首结果慢且恢复粒度粗；streaming decode、chunk manifest、bounded pipeline。**SOURCE VERIFIED**；实际ASR耗时 **NOT VERIFIED** |
| 14 | P1 | cache分散、key/lifecycle/eviction不统一 | waveform、preview、AI、ASR、project各自维护 | cache modules/services | 占用不可控、stale难诊断；content-addressed CacheManager + namespace budget。**SOURCE VERIFIED** |
| 15 | P1 | Provider capability/auth/timeout缺统一状态机 | `available=true`但`authenticated=false`，随后仍走150 s失败 | AI provider/UI | UI误导；probe结果、auth、model、vision/stream能力进入typed state。**MEASURED** |
| 16 | P1 | Transform几何是Qt近似而非renderer metrics | 固定0.80 em、Qt layout估算、alpha24整框填充 | transform overlay/coordinate mapper | box偏移、遮字幕；renderer返回layout/glyph/visual bounds。**SOURCE VERIFIED + FORMAL HEADED VERIFIED** |
| 17 | P1 | 字体/弹窗和selector刷新仍触发大量枚举/重绘 | font action 88.7 ms、93 paint/60 layout/11 style | style inspector/font model | 常用动作不稳；字体model常驻、增量filter、popup复用。**PROFILED** |
| 18 | P2 | 页面theme与组件语法分裂 | Smart Glossary source/review与主应用明显不一致 | theme/pages/glossary | 信任与可学性下降；Design System V2 tokens + common skeleton。**FORMAL HEADED VERIFIED** |
| 19 | P2 | 现有performance harness已漂移 | `profile_gui_performance.py`因 `_inline_editor is None`在当前checkout失败 | scripts/tests | 回归无法自动闭环；用public action driver、fixture contract和JSON schema version。**MEASURED** |
| 20 | P2 | 正式headed证据仍缺真人点击、真实ASR和export round-trip | P6.7/P6.8与本轮均为harness；AI是真provider失败，但非成功链 | acceptance/release | 自动通过被误当产品验收；建立human checklist + recorded fixture + artifact hashes。**SOURCE VERIFIED** |

---

## 23. Framework Recommendation

### Options

| Option | Runtime/video/timeline | UI/design flexibility | Migration cost | Long-term fit |
|---|---|---|---|---|
| 1. Continue Qt Widgets only | mpv/native ownership成熟；在正确state/index下可很快 | 高级动效、复杂style lab和responsive layout成本高 | 最低 | 适合shell和普通表单，不适合承载下一代live visual surface |
| 2. PySide6 shell + QML/Qt Quick hot surfaces | scene graph更适合timeline、Transform、live cards；仍能保留Qt/mpv/service | 明显高于Widgets，可共享typed Python/C++ models | 中等，可逐面替换 | 最平衡 |
| 3. Web frontend + native backend | Canvas/WebGPU可做视觉层，但libmpv/native window、文件/进程/IME桥复杂 | 最高灵活度 | 很高，等同重建大部分交互与可靠性 | 不建议作为当前产品主路线 |
| 4. Electron/Tauri shell | 生态丰富；Electron资源成本高，Tauri仍需自建视频/renderer桥 | 高 | 高，双runtime和打包/诊断面扩大 | 对本地ASR/视频桌面工具收益不足 |
| 5. 全C++ Qt/QML | 最强可控性能与native集成 | QML灵活 | 极高，Python ASR/AI生态桥接成本大 | 只适合证实为CPU/IPC瓶颈的窄层 |

### Decision: HYBRIDIZE, do not rewrite

继续使用 **PySide6作为产品shell、窗口、项目/任务编排和成熟表单层**；把 **timeline、Transform、live subtitle renderer、A/B Style Lab等持续绘制的hot surfaces渐进迁移到QML/Qt Quick**；只把已profile证明需要的窄路径（libmpv bridge、frame transport、几何/索引或GPU renderer）放入C++扩展。**INFERRED**。

这不是“PySide6本身慢”的结论。本轮最大的延迟来自同步IPC、全量serialization、进程生命周期、刷新风暴和双状态源；若直接换框架而保留这些contract，问题会一起迁移。**PROFILED + INFERRED**。

进入QML前置条件：

1. 先建立与UI无关的 typed `StudioState`、indexed edit runtime和command transaction。
2. mpv、ASR、renderer、AI均经service/actor边界提供async state，不让QML再直接编排subprocess。
3. 同一 `VisualDesignGraph`编译Native/Live/Export；QML不是第四套事实源。
4. 用一块surface（建议timeline）做vertical slice，验证6小时项目、DPI、IME、accessibility和package；达标后再扩张。

框架迁移尚未实施，性能收益 **NOT VERIFIED**。

---

## 24. What Should Remain Untouched

这里的“保留”指保留contract与已有正确方向，不代表内部hot implementation永远不改。

- **Versioned project/schema与迁移责任**：项目可恢复、字段可演进的方向正确；不要为新UI另造不兼容项目格式。**SOURCE VERIFIED**。
- **Command + Undo/Redo语义**：Razor、ripple、style apply作为可撤销命令是正确产品基础；优化delta storage而不是绕过command。**SOURCE VERIFIED**。
- **StudioSession / controller / workspace extraction方向**：将page状态和runtime职责外移的边界值得继续，不要重新塞回巨型widget。**SOURCE VERIFIED**。
- **Persistent native mpv ownership**：一个MpvCanvas/原生播放面持续拥有播放，不因切tab/overlay反复重建；改异步IPC而不是替换成熟播放核。**SOURCE VERIFIED + FORMAL HEADED VERIFIED**。
- **Waveform LOD与visible-range思路**：基础cue canvas在10k cue仍约11.9 ms paint，说明裁剪/LOD方向有效；修clip/candidate附加层，不推倒健康部分。**MEASURED**。
- **ASR service、cancel、role-specific environment和cache-correctness方向**：模型warm reuse和可取消服务应保留；改成incremental pipeline。**SOURCE VERIFIED**。
- **VisualCueSnapshot边界**：UI与renderer交换不可变snapshot/hash是正确方向；应把它升级为canonical graph的compiled snapshot。**SOURCE VERIFIED**。
- **StyleRecipe的表达方向**：advanced fill/motion/layout需要结构化schema；保留版本化recipe概念，消除与SubtitleStyle的双向真值。**SOURCE VERIFIED**。
- **统一process wrapper的隐藏窗口/编码/终止策略**：所有外部进程继续走同一受控入口；扩展为broker而不是回到散落 `Popen`。**SOURCE VERIFIED**。
- **Export/render queue与artifact-first验收**：长任务应可排队、取消、重试并留下可核验artifact；不要改成阻塞modal。**SOURCE VERIFIED**。
- **Autosave/recovery与project isolation**：普通用户恢复路径优先级高；性能修复不得牺牲原子写入、backups或跨项目隔离。**SOURCE VERIFIED**。

---

## 25. Recommended Next Stages

### P7.1 — Runtime Performance Foundation（第一优先）

**Objective**：先消除所有surface共同承担的同步阻塞与全量状态传播，不做视觉重写。

**Scope**：

- indexed immutable `EditSequenceRuntime` + delta command transaction；读操作绝不序列化/写回。
- typed dirty flags与batched state commit，取消无关的full `changed`/repolish。
- mpv actor：async command queue、property observe cache、coalesced seek；UI thread零named-pipe等待。
- minimal shell + lazy routes；capability/provider/export探测进入后台broker + TTL cache。
- 修复并版本化25-action profiler，加入event-loop lag、IPC、paint/layout/style/process/thread计数。

**Expected benefit**：所有Studio surface共同获得更低input latency，cold/open/edit不再互相叠加阻塞。  
**Risk**：state transaction和Undo边界改错会造成隐蔽数据丢失或stale view。  
**Dependencies**：固定project fixtures、public action driver、原子autosave/recovery tests。

**Acceptance gates**：cold shell可交互 <800 ms；普通project shell <300 ms、可操作 <800 ms；simple command首反馈 <50 ms；播放/拖动event lag p95 <16.7 ms；seek/razor/preset trace中读操作 `store()` 为0、全量sequence conversion为0；UI thread同步mpv IPC为0。必须有自动matrix和真人键鼠验收，两者分开记录。目标 **NOT VERIFIED**。

### P7.2 — Long-media / Timeline / ASR Runtime

**Objective**：让2–6小时素材成为常规输入，而非压力测试。

**Scope**：clip/candidate/marker viewport index与virtual model；incremental waveform/proxy；content-addressed cache/resource governor；streaming decode + resumable ASR chunk manifest；后台任务优先级。

**Expected benefit**：长录播首开、seek、timeline与首个识别结果都可渐进完成。  
**Risk**：timebase/index失配、cache invalidation和partial-ASR merge会引入跨阶段错误。  
**Dependencies**：P7.1 typed state/delta、稳定cue identity、媒体hash/timebase contract。

**Acceptance gates**：6小时、10k cue + 1k混合clip/candidate/marker的viewport paint p95 <33 ms；seek首反馈 <50 ms；首个ASR cue不等待whole-file decode；取消/重启只重做未完成chunk；cache超预算能稳定回收且不删project-pinned artifact。**NOT VERIFIED**。

### P7.3 — Persistent Renderer and Provider Services

**Objective**：把秒/分钟级preview与AI失败变为可持续、可取消、可诊断的task。

**Scope**：persistent Node/Chrome renderer、RAM/shared-memory frame transport、render coalescing；AI broker、auth/capability state、stream/deadline/cancel、provider fallback；统一task telemetry。

**Expected benefit**：普通style进入亚100 ms反馈路径，motion/AI比较从秒到分钟的等待降为可交互任务。  
**Risk**：常驻Chrome/provider的内存、认证、崩溃恢复和orphan lifecycle复杂度上升。  
**Dependencies**：P7.1 process broker/resource governor、versioned request schema、hidden-window acceptance。

**Acceptance gates**：warm low-fidelity preview <300 ms、三张可比较卡首屏 <2 s、7-frame motion <2 s；切属性只保留最新job；provider未认证在2 s内给明确action，不再等待150 s；无可见helper窗口、无orphan。**NOT VERIFIED**。

### P7.4 — Canonical Style / Transform Fidelity

**Objective**：UI、Native、Live和Export对同一设计只存在一个事实。

**Scope**：versioned VisualDesignGraph；SubtitleStyle单向compile；N-layer stroke/fill/panel/motion；renderer metrics；Transform layout/visual bounds；snapshot/pixel parity。

**Expected benefit**：Gradient/Stroke、Transform和AI Apply不再因renderer或UI路径不同而失真。  
**Risk**：project migration、字体差异和pixel threshold不当会制造大范围视觉回归。  
**Dependencies**：P7.3 live renderer、golden fixtures、renderer capability manifest和schema migration。

**Acceptance gates**：Gradient + 20 px白stroke回归；9 alignment、多字体、多DPI、多行/rotation；Native/Live/Export达到定义的pixel threshold；每次apply为一个可审计、可撤销delta。**NOT VERIFIED**。

### P8 — Product UX and Design System V2

**Objective**：在runtime contract稳定后收敛信息架构和ordinary-user路径。

**Scope**：Home/Library/Studio主链、Review Queue、A/B Style Lab、统一任务/错误/恢复状态、tokens/components、keyboard/accessibility、NLE interoperability。

**Expected benefit**：功能从“都能找到”收敛为可学习、可恢复、适合高频剪辑的工作流。  
**Risk**：只做视觉替换会破坏熟练用户肌肉记忆，且可能掩盖未完成runtime contract。  
**Dependencies**：P7.1–P7.4性能与视觉事实稳定、真人task研究、keyboard compatibility map。

**Acceptance gates**：新用户从媒体到首个可编辑cue、完成一次纠错、完成一次导出；现有用户完成keyboard review；真实用户点击、录屏、task completion/error recovery与artifact核验。本阶段headed harness不能替代真人。**NOT VERIFIED**。

### Stop condition

P7本轮到此只交付审查报告；未修改production代码、未开始上述任何阶段、未把建议写成“已修复”。
