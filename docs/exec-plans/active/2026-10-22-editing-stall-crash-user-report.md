# 2026-10-22 0.8.2 用户回报：改字幕仍然很卡、会闪退——诊断与整体优化计划

## 一句话

用户在公开 0.8.2（`922845fe`）上回报：改字幕还是很卡，而且会闪退，附了回报 ZIP `report-eb10d3bd3a3449cc`。

结论：**卡顿不是某一个慢函数，而是同一个进程里几条后台 Python 线程在每次编辑后都把整份工程重做一遍，和界面线程抢 GIL。** 在这位用户的工程上（2090 条双语字幕、62 MB 工程文件），闪退那一场 606 秒里界面有 549 秒是卡住的。另外找到一个确定的程序错误（全局事件过滤器每次点击都抛 TypeError，每次卡约 2 秒）。闪退是在自动保存线程里的原生访问违规，最可能的原因是后台线程跑了完整垃圾回收、在非界面线程析构了 Qt 对象，但没有原生 dump，不能定论。

本文件目前只有诊断和计划，**还没改任何代码**。

## 用户和环境

- 程序：0.8.2 打包版（`release-0.8.2`，`922845fe`，来源指纹 `b451eb61`）。
- 电脑：16 线程 AMD、32 GB、RTX 3070 Ti，单屏 2560×1440 144 Hz 100%。硬件不是瓶颈。
- 工程：2090 条字幕、双语（译文在上）、6 个说话人、字幕样式走网页主题（Remotion）路线；工程文件 62,434,620 字节；素材 1080p60 H.264，约 98 分钟，5.6 GB。
- 主进程常驻约 1.5 GB、82 个线程。
- 回报 ZIP 与本次分析脚本：`tmp/stall-report-20261022/`（不进版本库）。

## 实测数字（来自回报 ZIP，已去掉日志里重复记录的卡顿）

| | 闪退那场 | 闪退后重开那场 |
| --- | --- | --- |
| 记录时长 | 606 秒 | 364 秒 |
| 界面卡住（≥约 0.25 秒）次数 / 合计 | 402 次 / 549 秒 | 216 次 / 191 秒 |
| 其中 ≥1 秒 / ≥2 秒 | 174 / 70 | 46 / 18 |
| 最长一次 | 22.9 秒 | 10.0 秒（恢复提示期间） |
| 改一条字幕（`cue.edit`） | 33 次，中位 416 ms，最长 1.2 秒 | 8 次，中位 405 ms |
| 查找替换每打一个字（`cue.search`） | 5 次，中位 2.3 秒，最长 4.3 秒 | — |
| 自动保存 | 30 次（约每 20 秒一次） | 6 次 |
| 完整垃圾回收（第 2 代） | 42 次，每次 0.36–0.53 秒 | 18 次 |

重开那场：从自动恢复版本打开用了 32.8 秒，第一次出声音在 95.6 秒。

## 原因

### 1. 总根因：后台 Python 线程把界面线程饿住（GIL）

PySide 在每次调用 Qt 时都会放开 GIL，回到 Python 时再抢回来。只要同进程里有一条线程在跑纯 Python 的重活，界面线程每回一次 Python 都要排队。所以卡顿的堆栈散落在画时间轴、画图标、读主题颜色这些本来很快的地方——它们不是慢，是在等 GIL。回报里约 74% 的卡顿采样根本没有 Python 帧（停在 Qt 里等着回 Python）。

本机实测（`tools/gil_convoy.py`、`tools/gil_sweep.py`，PySide 6.9.2，同版本 Python 环境）：一次约 2 ms 的绘制，旁边有一条忙碌的 Python 线程时：

| 线程切换间隔 | 这次绘制要多久 |
| --- | --- |
| 5 ms（Python 默认） | 约 122–125 ms |
| **1 ms（Studio 现在设的值）** | **约 157 ms，没有改善** |
| 0.9 ms / 0.5 ms / 0.1 ms | 约 17–21 ms |

`studio/gui_thread_handoff.py` 把间隔设成 `min(原值, 0.001)`。在 Windows 上 1 ms 的等待会落到 15.6 ms 的系统时钟刻度，等于没设；小于 1 ms 才有效。校对工作区用的 0.3 ms（`glossary/glossary_proofread.py`）是有效的。

### 2. 每次编辑后，后台把整份工程重做一遍

这是让上面那条线程一直忙着的原因。卡顿时的线程快照里，忙的总是下面几条：

- **字幕预览缓存** `rendering/caption_playback_cache.py`：每次编辑都会改 `visual_revision`，下一次准备字幕就把全部字幕重建一遍（`materialize_caption_project`：重建 2090 个字幕对象，双语再生成 2090 条译文，每条都做样式解析、deepcopy、JSON 编解码、排版测量）。排版缓存 `layout_caption` 等是 `lru_cache(maxsize=4096)`，双语一共约 4180 条，循环访问时命中率是 0（`tools/font_cost.py` 实测 12540 次全不中）。
- **自动保存**（`studio_ui._start_autosave_worker` → `projects/studio_project.save_autosave_revision`）每次：
  - 在**界面线程**冻结快照：中位 289 ms、最长 701 ms。`generation_metadata`、`edit_history`、`original_outputs` 每次都整份重新冻结；`asr_evidence` 和 `studio_state` 为了判断有没有变，每次先整份 `marshal.dumps` 一遍。
  - 后台：整份解冻成字典（中位 588 ms）→ `json.dumps`（中位 276 ms）→ **把上一份 62 MB 自动保存整份 `json.loads` 回来，只为读一个 generation 数字**（没计时）→ **为了写指纹边车再整份 `json.dumps` 一次**（没计时）→ 写盘。标准库 JSON 的 C 实现在整段编码/解码期间都不放 GIL，界面线程这段时间一行 Python 都跑不了。22.9 秒那次卡顿时，自动保存线程正卡在指纹那次 `json.dumps`。
  - 解冻产生上百万个临时对象，触发第 2 代垃圾回收：22 次发生在自动保存线程，每次约 0.47 秒，回收期间所有线程都停。
- **ASS 预览快照**在界面线程每次编辑中位 128 ms（92 次合计 13 秒）；字幕画面合成 `caption.scene` 在界面线程中位 207 ms。

### 3. 查找替换每打一个字都深拷贝整份工程

`studio/studio_find_replace.py` 的 `PreviewBinding._document_fingerprint` 用 `dataclasses.asdict(project)`（连同 ASR 证据整份深拷贝）再 `json.dumps` 再算 SHA-256，**在界面线程**，每次实时搜索都做；`matches()` 应用时再做一次。这位用户每打一个字卡 2–4 秒。

### 4. 确定的程序错误：全局事件过滤器对 QWindow 调 `isAncestorOf`

`studio/studio_ui.py` 的 `eventFilter` 装在整个 `QApplication` 上（第 704 行）。正在编辑字幕时点任何地方，Qt 先把按下事件发给顶层窗口的 `QWindow`；0.8.2 第 1226、1233 行（现在共享树第 1211、1218 行）对它调用 `QWidget.isAncestorOf(watched)`，类型不对抛 TypeError。PySide 生成这条错误信息时会遍历 `sys.modules`、逐个 `stat` 模块文件（`shibokensupport/signature/mapping.py`）；在 GIL 争用下这一下就是约 2 秒（回报里一次 2 秒卡顿 34 个采样全在这里）。闪退那场出现 31 次，重开后 4 次。抛错后后面的提交逻辑也没执行。

修法是先判断 `isinstance(watched, QWidget)`，一行改动。

### 5. 闪退：自动保存线程里的原生访问违规（未定论）

`crash/…-native.txt`：`Windows fatal exception: access violation`，出错线程是自动保存线程，停在 `projects/studio_revisions.py:103 RenderCueDTO.to_dict` 的 `list(self.evidence_refs)`。这一行是纯 Python，本身不可能访问违规，真正出错的是从它进入的原生代码。最可能：这里分配内存触发了完整垃圾回收，回收在**自动保存线程**上析构了某个带 Qt 对象的循环引用，Qt 对象在非界面线程被删掉。回报里确实看到第 2 代回收跑在 `studio-autosave`、`caption-prepare`、`process-window-diagnostics` 三条后台线程上。这和 10-14 修过的“对话框交给 Python 循环回收时崩溃”是同一类（`KNOWN_ISSUES.md`），那次只给 `SpringDialog` 和无边框下拉加了保护。

还不能定论：ZIP 没带原生 dump（`dumps_included: false`），看不到出错的原生模块；同一时刻字幕预览线程在 PIL/FreeType 里、缩略图线程在解码，也不能完全排除它们。

### 其他观察

- 62 MB / 2090 条 ≈ 每条 30 KB。回报不含内容，看不出是 ASR 证据、字幕存档还是编辑历史占的；但以上每一项开销都和文件大小成正比。
- 诊断记录本身也有成本：`event_log` 在界面线程做 JSON（采样里出现过），`process-window-diagnostics` 用 Python 回调枚举窗口；`events.jsonl` 里有一部分卡顿（640 笔里约 22 对）和卡顿快照隔几毫秒记了两笔。

## 优化计划

原则：**编辑一条字幕的成本只能和改动的字幕数有关，不能和工程大小有关；界面进程里不允许有长时间跑纯 Python 的后台线程。**

### 阶段 0：低风险、立刻见效（约 1–2 天）

1. `eventFilter` 加 `isinstance(watched, QWidget)` 判断（两处，另查同文件第 1275 行以外的同类调用）。
2. `GuiThreadHandoff` 的间隔改为 0.5 ms（小于 1 ms 才在 Windows 生效）。
3. 自动保存：不再读回上一份文件取 generation（同会话内存里记住已写的最大 generation）；指纹从同一份序列化结果算，不再第二次 `json.dumps`。
4. 查找替换：文档指纹改用运行时修订号 + 字幕行指纹，不再 `asdict` 整份工程。
5. 排版测量缓存改成按工程字幕数放大或按字幕内容键的字典，避免 4096 上限循环失效。

验收：同一份 2000 条双语 + 网页主题 + 约 60 MB 证据的合成工程，`scripts/verify_editor_diagnostics_headed.py --edit-soak` 10 分钟：不再有 TypeError；查找每字 < 100 ms；Enter 到空闲 P95 比改前明显下降（数字以改前实测为基线写进本文件）。

### 阶段 1：每次编辑只做改动部分（约 1 周）

1. 字幕预览缓存增量化：保留已物化的工程，按 `StateDelta.affected_cue_ids` 只替换改动的字幕和对应译文；样式/配方变了才整份重建。
2. 自动保存快照：大块元数据（`asr_evidence`、`generation_metadata`、`edit_history`、`original_outputs`、字幕存档）改用“改动计数”判断是否需要重新冻结，不再每次整份 `marshal` 比对。界面线程上的快照目标 < 20 ms。
3. ASS 预览快照、`caption.scene` 合成同样按改动字幕增量。
4. 垃圾回收只在界面线程做：后台线程不再触发自动回收（关闭自动回收 + 界面线程定时回收第 0/1 代、空闲时回收第 2 代），同时修掉第 5 条的崩溃路径。需要配合 1–3 减少临时对象，否则第 2 代会更久。

验收：同一组 soak，界面线程每次编辑的总耗时中位 < 100 ms；10 分钟内没有 > 500 ms 的卡顿；自动保存期间界面线程最长停顿 < 50 ms。

### 阶段 2：保存格式（需要你决定，涉及用户数据）

1. 自动恢复改成“小检查点 + 追加编辑日志”，或把不会再变的大块（ASR 证据、原始输出、字幕存档）拆到按内容哈希命名的旁路文件，自动保存只写会变的部分。62 MB 每 20 秒重写一次会变成每次几 KB。
2. 撤销改成存改动而不是整表快照（`KNOWN_ISSUES.md` 已记录“每次编辑都对全部字幕做撤销快照”是根源之一）。

`.2byteproj` 正式格式不动的前提下，可以只改自动恢复文件；改正式格式要另写 ADR。

### 阶段 3：重活移出界面进程（较大改动）

已经有“冻结 DTO 交给后台”的设计（`SubtitleRenderRevision` / `PersistenceRevision`），ASS 编译也已经在子进程里。把字幕物化/排版、自动保存序列化、QC 扫描也放进常驻工作进程，只传改动（不是每次整份工程），界面进程里的线程只做等待 I/O 的事。这样 GIL 争用从结构上消失。

不考虑：换 Python 3.13 无 GIL 版本——PySide 6.9 对它还不是正式支持。

### 诊断补强（可与阶段 0 一起）

- 卡顿时顺带记录各线程这段时间的 CPU 时间，直接点名“谁拿着 GIL”。
- 原生访问违规时写 minidump，回报时可选附带。
- 回报里加“工程各顶层字段大小”（只有字节数，不含内容），下次能直接看出 62 MB 是什么。
- 修掉 `events.jsonl` 部分卡顿记录重复两笔。

## Non-goals

- 本计划不改 Recognition 结果格式、`.2byteproj` 正式格式、设置格式（阶段 2 只在你同意后动自动恢复文件）。
- 不处理播放中 mpv 的“property unavailable”（115 次）等与编辑卡顿无关的问题。

## 需要你决定 / 需要用户配合

- 阶段 0 是否开始（建议在 0.8.2 发布分支 `922845fe` 的工作树上做，按惯例 `tmp/<round>/source`）。
- 阶段 2、3 的方向。
- 能否向这位用户要工程文件，或至少下一版回报里的字段大小。

## Progress

- 2026-10-22 凌晨：解析回报 ZIP（两场会话、7025 笔事件、两份崩溃堆栈），对照 0.8.2 源码定位；本机实测 GIL 争用、切换间隔、错误类型调用代价和缓存命中率。只写了本计划，未改代码、未打包。
