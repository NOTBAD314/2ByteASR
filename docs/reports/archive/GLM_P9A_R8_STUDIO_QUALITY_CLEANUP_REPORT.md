# P9A-R8 Studio 播放/渲染质量与死代码清理报告

Date: 2026-08-31（晚，接 P9A-R7.2 基线）
Baseline: P9A-R7.2 / build v7.18-asr-result-schema-v2（ASR 主链未触碰，四文件 PIPELINE_BUILD_ID 一致性复核通过）

本轮目标：代码质量清理（删除死路径/重复逻辑/状态镜像）+ Studio 播放与渲染路径的真实 bug 修复 + UI 线程阻塞消除。不做为重构而重构的重写。

## 一、根因与修复

### 1. 渲染对话框/导出页 UI 线程冻结（F 类，最严重）
- 根因：`encoder_choices` 在缓存缺失时同步执行 `ffmpeg -encoders`（timeout 20s）+ 每个硬件编码器一次 8 帧试编码（每个 timeout 20s）。`StudioRenderDialog.__init__` 和生产导出页 `StudioExportWorkspace._resolved_encoder` 都在 UI 线程调用它。冷缓存 + 慢机器 = 打开渲染界面冻结数十秒。
- 修复：
  - `studio_render.py` 新增 `cached_encoder_choices()`（纯缓存读，None=无缓存）；`encoder_choices` 语义不变，仅供渲染 worker 线程的权威探测（`select_encoder`）。
  - `StudioRenderDialog`：冷缓存 → 后台线程跑 `scan_encoder_capabilities` → `encoders_ready` 信号回填；构造函数零子进程。带防循环守卫（扫描失败只报一次"未能检测可用编码器"）。
  - `studio_export_ui.py`（生产按钮"压制成片"实际打开的页面）：`_populate_encoders` / `_resolved_encoder` 改 cache-only，冷缓存时回退软件编码器提示；真实探测仍在渲染 worker。
- 测试：新增 `test_render_dialog_cold_cache_scans_encoders_in_background`（断言构造函数不同步探测 + 扫描后单次报告不循环）。
- 真实验证：headed 冷缓存（删除 capability cache）打开导出页即时响应，AX 快照立即返回 = UI 线程从未阻塞。

### 2. 工程打开后播放头恢复的 seek 竞态（真实 bug）
- 根因：`_restore_playhead` 用 20×100ms 重试循环 + `accurate=True` seek。但生产路径 seek 走 `post_seek`（actor 队列、fire-and-forget）：mpv 文件初始化期间拒绝的 seek 错误被 actor 吞掉，重试循环永远不会触发 —— 播放头可能静默丢失；而异常分支理论上最坏 20 次精确 seek 风暴。
- 修复：`MpvCanvas.load()` 新增 `start_seconds` 参数，复用既有的 `post_load_at` 原语（`loadfile <url> replace -1 {"start":...}`，多轨切换同款原子 load+seek），并同步推进 playback clock 乐观播放头。`_restore_playhead` 及其重试循环删除。
- 测试：新增 `test_project_open_restores_playhead_with_atomic_loadfile_start`（断言单条 loadfile-start 命令、无裸 loadfile+seek）。
- 真实验证：headed 三次打开工程（startup 路径 + 工程库"继续编辑"路径 + 二次启动），存档 35127ms → 播放头 00:35.133，三次全部精确恢复。

### 3. splitter 拖动不重分级右侧面板标签（真实 UX bug，被过时测试掩盖）
- 根因：`_update_context_tab_labels` 只挂在页面 `resizeEvent`；用户拖 splitter 改变抽屉宽度不触发页面 resize，标签停在旧层级（full/medium/icon）。
- 修复：app 级 eventFilter 增加 drawer `Resize` 分支直接重分级。
- 测试：p202 过时断言（期望带空格的 "AI 设计" 与 510px 宽度）改写为现行三档契约，并覆盖 splitter 拖动两个方向的转换。

### 4. 首启向导静默吞异常
- 根因：`_run_first_run_wizard` 整体 `except Exception: pass` —— 向导崩溃时首次运行用户无模型配置且无任何日志。
- 修复：打印 traceback + `_startup_mark("FIRST_RUN_WIZARD_FAILED")`。

## 二、删除清单（更少的状态/分支/重复）

| 删除项 | 位置 | 行数 | 为什么是死的 |
| --- | --- | ---: | --- |
| `StudioPlayerBackend` Protocol + `ExternalMpvBackend` | studio_mpv.py | ~65 | 纯转发包装；"未来 libmpv 后端"从未落地；`is_in_process`/`supports_canvas_events` 写后无人读（仅一个历史脚本 getattr）。MpvController 现在是唯一进程 owner |
| 非 actor `_send` IPC fallback | studio_mpv.py | ~26 | `start()` 必建 actor，未启动时 `running=False` 先抛——生产不可达；与 actor 的 `_exchange_on_pipe` 重复整套 JSON 协议。唯一使用它的测试改走生产 actor 路径 |
| `load_edl` | studio_mpv.py | 8 | 全库零调用 |
| 6 处 `_remember_desired` 死存储 + 3 处 pop | studio_mpv.py | ~14 | seek/subtitle-file/overlay:* 不在 `_REPLAYABLE_DESIRED_KEYS`，永远不重放（重放即打包 EXE 倒退 seek 循环的老 bug） |
| `_poll_p74c_attach` 诊断轮询 + 调用点 | studio_ui.py / studio_project_controller.py | ~75 | P74C 轮次专用：每 50ms×80 次读全量 observed properties 纯为验收 trace；生产每次开工程都跑 |
| 16 个已关闭轮次 audit 接线 | ui.py `run_desktop_app` | ~145 | P64/P73B/P74/P74B/P74C/P74D/P8A/P8A_R1/P8B/P8C/R31/P9A_R1/R2/R6/R7 环境门分支，全部只被一次性 scripts/verify_* 消费；启动插桩（STARTUP_OPEN_STUDIO 等）保留 |
| 3 个字幕时间码 parser → 1 | studio_project.py / studio_ui.py | ~30 | `_ass_clock_ms`、`_subtitle_time_ms` 各自为政（连畸形行的行为都不一致）；统一为 `parse_subtitle_timecode_ms`（同时接受 ASS `H:MM:SS.cc` 与 SRT `HH:MM:SS,mmm`） |
| 2 个 ASS Dialogue 解析器 → 1 | 同上 | ~20 | `_recover_preview_cues` 与 `_read_subtitle_cues` 重复 `split(",",9)`+去 tag+`\N` 展开；统一为 `parse_ass_dialogue_line` |
| probe 内 5 处 `\N` 归一化 + 循环内 import | studio_ui.py | ~25 | 提取 `_ass_text_forms`；`normalize_candidate_text` 不再在候选循环内逐次 import |
| 无用 `StudioRenderDialog` import | studio_ui.py | 1 | 生产按钮已改开 StudioExportWorkspace（对话框本身保留：性能守卫脚本与主题测试仍在用，已按异步化修复） |
| 无人用的 `controller._lock` | studio_mpv.py | 1 | 随 fallback 删除 |

净变化约 **-370 行生产代码**，新增约 +120 行（两个 bug 修复 + 共享 parser + 回归测试）。

## 三、过时测试修正（全部为断言过期，非行为回退）

1. `test_p202_context_tabs...`：旧断言先于 workspace 重构（"AI 设计"带空格 / 默认宽度全标签）。
2. `test_recognition_output...`：`video.load` patch lambda 不接受新增的 `start_seconds` kwarg。
3. `test_safe_fix_ui...`：QC 分析已改为 `singleShot(0)` 延迟，缺 `processEvents()`。
4. `test_export_layout_compact`：导出页布局已改响应式双档（compact 460/full 680）。
5. `test_visual_snapshot_preserves_recipe_on_transform`：快照 recipe 契约已从"pristine"改为"effective"（`_materialize_recipe_appearance` docstring 明确的有意设计：字形外观随样式记录重解析、motion 归 recipe 所有）。
6. `test_p74b frozen/导出符号`：`main_python_executable` 已 registry 优先（含 legacy_desktop_checkout 全局回退，开发机必命中）—— 测试改为隔离 registry 验证 exe 目录兜底；☑/● Unicode 指示符已被原生复选框替代（代码注释明确记录 Windows 双指示器问题），改状态断言。
7. `test_studio_secondary_theme`：monkeypatch 目标 `encoder_choices` → `cached_encoder_choices`。

## 四、验证矩阵

### 自动测试（.venv-main，分文件跑）
- test_studio_mpv 20 ✓ / test_studio_ui 75 ✓（分两半）/ test_studio_project ✓ / test_studio_review ✓ / test_studio_render ✓ / test_studio_secondary_theme 7 ✓ / test_p25_3b+3c+p53 38 ✓ / test_p74b 10 ✓ / test_studio_ai+service_layer+commands 37 ✓ / test_ui_information_architecture 16 ✓ / test_home_responsive_cards 3 ✓ / test_ui_motion 21 ✓ / test_release_readiness 16 ✓
- 已知环境问题（非本轮引入）：单进程跑大量 Qt 测试会 GDI segfault（P8C-R3 已记录的 pytest 127 闪退）；改动前的基线全量跑同样崩溃。test_ui_polish_round 在文件级跑到 92% 后崩，最后一个测试单跑通过。

### headed 真实路径（quick_start.py 源码路径，真实用户 LOCALAPPDATA）
- 3 次启动（插桩 startup ×2 + 工程库"继续编辑"×1），窗口/Studio/mpv surface 正常。
- mpv 播放：AXPress 播放按钮后 00:35.133 → 00:44.147 → 01:23.667 持续前进；时间轴跟随播放头；ASS 字幕在画面上正确渲染（截图确认）。
- 播放头原子恢复 3/3 精确（00:35.133 vs 存档 35127ms）。
- 导出页：热缓存即时全填充（H.264·自动·推荐 / ~110MB 预估）；冷缓存（手动删 cache）同样即时打开、无阻塞。
- 完整渲染 E2E：准备工程 ✓ → 准备字幕 ✓ → 高级样式渲染（Cyberpunk recipe，产出 subtitle-overlay.mov）✓ → ffmpeg 编码（~20s，1.6GB 工作集）✓ → 封装 ✓ → 成功页 ✓。产物 110.333s / H.264 1920×1080 / AAC / 99.59MB；ffprobe 通过 + `ffmpeg -v error -f null -` 全量解码 exit 0。验证后产物已清理。
- 退出干净：无 python/mpv/ffmpeg 残留进程。

### 未验证 / 未做
- 打包 EXE 未重建（源码路径已覆盖生产代码路径；构建 ID 契约未动）。
- ASR 主链未触碰（用户已真人验证基线）。
- `ui.py` `_background_preload` 五层嵌套吞异常、`MpvCanvas` 六处位置状态镜像：已知问题但本轮不动（前者是启动关键路径风险大于收益，后者是 R3 时钟/epoch 设计的一部分，贸然合并会破坏 seek 确认语义）。

## 五、遗留风险与建议
1. `StudioRenderDialog` 与 `StudioExportWorkspace` 并存：前者生产不再打开（按钮改开后者）但仍被性能守卫脚本使用。若下一轮重构导出 UI，建议合并后删除旧对话框。
2. 14 个 `*_runtime_audit.py` 模块与 `scripts/verify_*` 接线已成无主代码（本轮只移除了生产接线，模块保留在库中）。可在下一次大扫除时随 git 历史删除。
3. 长视频/FLV 专项稳定性（38 分钟片源 soak、RSS 高水位）沿用 P22 结论：需要 2-4 小时交互式 soak，本轮未重复。
