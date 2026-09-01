# GROK-4.6 P5.3 阶段报告 — 产品完成度 / 导出反馈 / 主题 i18n / 批量文本

日期：2026-08-23 · 分支：`feature/subtitle-studio` · 前置：`GROK46_P5_2_STAGE_REPORT.md`

**未 git commit / stash / reset。** 基线是当前 dirty tree + P5.2 报告。

截图与数据：`tmp/p53-accept/`

---

## 一、总览

| # | 诉求 | 状态 | 证据 |
|---|------|------|------|
| P0 Native 进度模型 | **COMPLETED** | `native-30s-progress.json` / `native-2min-progress.json` / `native-range-3min-progress.json`：prepare → subtitles → encode → mux；`max_percent_jump=0.0`；首个 encode 包约 4% 而非 65% |
| P0 Stage UI | **COMPLETED** | `export-stage-prepare.png` 显示 `…` 不是 `0%`；`export-stage-advanced.png` / `export-stage-encode.png` 五阶段卡片真实切换 |
| P0 Advanced 真 Remotion 导出 | **IN PROGRESS** | 阶段回调已接到 Remotion/composite；本轮未再跑 live Remotion 短片 wall-clock |
| P1 Result Card | **COMPLETED** | `export-result-card.png`：中央大卡、无第二弹窗 |
| P2 Mascot 兔耳 | **COMPLETED** | `recognition-plum-header.png`：两只兔耳完整 |
| P2 深色窗口控件 | **COMPLETED** | Recognition / Studio toolbar 最小化、最大化、关闭均为浅色图标 |
| P2 工程库品牌 | **COMPLETED** | `library-brand.png`：大号「优兔泊」+ `← 返回字幕识别主页` |
| P3 Theme / Contrast | **COMPLETED** | Plum `SpringDialog` 不再暖白；drop 文案实测 `color: #fff5f1` |
| P4 i18n 全面收尾 | **IN PROGRESS** | 有 zh / en / ja 真截图；识别页与工程库仍有部分动态/漏网中文 |
| P5 文本工具箱 | **COMPLETED** | `batch-replace.png` + `tests/test_p53_stage.py` 一次 undo；AI 真调用 `ai-cleanup.json` |
| P6 Native 长片 / 4K 矩阵 | **COMPLETED** | `benchmark.json` + `benchmark-1080p.json`，真实 `尼奈早稻机VLOG.mp4` |
| P6 Advanced 拆时 | **IN PROGRESS** | 代码已打 `advanced_timings`；本轮未重跑 Remotion 长片 |

---

## 二、Root cause

### P0 0% 卡住再跳到 65%

不是进度条插值太钝，是进度模型只认 FFmpeg `out_time`。

1. `StudioExportWorkspace._progress()` 在没有 `out_time_ms` 时直接 `pass`，准备工程 / ASS / Remotion / 编码器初始化全部显示成 `0%`。
2. 四阶段卡片用百分比猜：`<2` 准备、`<6` 烧录、否则编码。
3. `advanced_renderer` 把 Remotion 映射成总进度的 0–65%，缓存命中直接 `out_time = duration * 0.65`。Remotion 日志若解析不到百分比，UI 就停在 0%，然后一下跳到 65%。

用户 9 分钟工程上的 20–30 秒 0% + 突然 65%，与 Advanced 路径吻合。

### P1 双完成弹窗

`_show_success()` 进入 Result Page 后又 `QTimer.singleShot(0, ExportSuccessDialog.exec)`。

### P2 兔耳被裁

`HeaderMascot` 默认 `focus_crop=(0.12, 0.22, 0.88, 0.98)`，切掉顶部 22%（耳朵），又放进 58px 高的 content row。

### P2 窗口控件

Studio `_window_control` 用 `_icon(..., INK)` 写死深色；`_sync_window_controls` 给 maximize 用无色 themed icon，所以只有最大化是白的。

### P3 高级设置暖白

`SpringDialog` 硬编码 `IVORY` + 未 retheme 的 `APP_QSS`，并在 `paintEvent` 里填暖色。Plum 主界面上弹窗永远是 Warm。

Drop 文案 `media_name` 曾写死 `color: #5d3e20`。

---

## 三、Changed files（本轮）

| 文件 | 作用 |
|------|------|
| `twobyteasr/studio_render.py` | `export_progress()` + Native 五阶段回调 |
| `twobyteasr/advanced_renderer.py` | Remotion/encode/mux 真实 stage；去掉 0–65 映射；`advanced_timings` |
| `twobyteasr/studio_export_ui.py` | Stage-aware UI、插值不超前、放大 Result Card、删除完成弹窗 |
| `twobyteasr/studio_text_tools.py` | 查找选项、整理、词库、AI JSON 解析 |
| `twobyteasr/studio_find_replace.py` | 三 tab 文本工具箱 + 预览后应用 |
| `twobyteasr/studio_ai.py` | 导出 `request_text_cleanup` |
| `twobyteasr/main_ui_branding.py` | 不裁耳朵，76×76 完整 artwork |
| `twobyteasr/ui.py` | Header 让 mascot 占用顶栏空间；drop 文案跟 token |
| `twobyteasr/main_ui_dialogs.py` | `SpringDialog` 跟当前 `ThemeDefinition` |
| `twobyteasr/theme_manager.py` / `studio_theme.py` / `qss_retheme.py` | 窗口控件、drop、工程库品牌 token |
| `twobyteasr/studio_workspace.py` / `studio_ui.py` | 工程库返回 + themed window icons |
| `twobyteasr/i18n.py` | P5.3 文案；walk QGroupBox / QTab / QAction |
| `twobyteasr/ui_theme.py` | contrast helpers |
| `tests/test_p53_stage.py` | 本轮验收 |
| `tests/test_p25_3b.py` `test_p25_3c.py` `test_studio_export.py` | 去掉 SuccessDialog，改 stage 断言 |
| `scripts/verify_p53_stage.py` `verify_p53_bench.py` `verify_p53_ai_cleanup.py` | 真程序截图 / 4K bench / AI 真调用 |

---

## 四、Tests

```
tests/test_p53_stage.py
tests/test_p25_3b.py::test_export_pipeline_stage_state
tests/test_p25_3c.py::test_success_actions
tests/test_studio_export.py
tests/test_theme_manager.py::test_retheme_qss_covers_every_theme
tests/test_p4_stage_fixes.py::test_p4_find_replace_*
```

`.venv-main`：上述用例通过（含 stage UI、Result Card、一次 undo、SpringDialog Plum、对比度）。

---

## 五、Real-app evidence / Screenshot paths

全部在 `tmp/p53-accept/`。

| 文件 | 证明 |
|------|------|
| `recognition-plum-header.png` | 兔耳完整；Plum 窗口控件浅色 |
| `recognition-plum-mascot.png` | Recognition 全页 |
| `recognition-plum-window-controls.png` | min / max / close 均为浅色 |
| `library-brand.png` | 优兔泊大标题 + 返回识别主页 |
| `library-window-controls.png` | Studio 工具栏窗口控件浅色 |
| `advanced-settings-plum.png` | 高级设置弹窗是 Plum，不是 Warm 白 |
| `advanced-settings-warm.png` | Warm 对照 |
| `export-stage-prepare.png` | `…` + 准备工程运行中，不是 0% |
| `export-stage-advanced.png` | 高级样式运行中，文案「正在准备高级字幕渲染…」 |
| `export-stage-encode.png` | `35% · 00:03 / 00:30 · 72 FPS · ETA`；UI 插值 18% 未超过 35% |
| `export-result-card.png` | 中央大卡，无第二弹窗 |
| `i18n-en.png` / `i18n-ja.png` | 工程库 en / ja；产品名保持「优兔泊」 |
| `batch-replace.png` | 找到 2 处预览 `它 → 她` |
| `native-*-progress.json` | 真 FFmpeg 阶段日志 |
| `benchmark.json` / `benchmark-1080p.json` | 真 wall-clock |
| `ai-cleanup.json` | DeepSeek 真调用 |

---

## 六、P0 进度行为（实测）

`尼奈早稻机VLOG.mp4` 切片，Native `h264_nvenc`：

| 片长 | wall | 阶段 | 最大 percent jump | 首个 encode 时间 |
|------|------|------|-------------------|------------------|
| 30s | 12.52s | prepare_project → prepare_subtitles → encode → mux | 0.0 | t=0.566s，`out_time=1.28s` ≈ 4.3% |
| 2min | 50.59s | 同上 | 0.0 | 同样先 indeterminate 再时间进度 |
| 3min | 76.59s | 同上 | 0.0 | 同上 |

准备阶段发送 `indeterminate=1`，UI 显示 `…` 和阶段文案，不再钉死 0%。编码阶段才用 media time。Advanced 不再把 Remotion 写进 encode 百分比。

本轮 **没有** 再跑 live Remotion 短片导出，所以 Advanced 真机 20–30s 卡顿的回归只在代码路径 + UI 模拟上关闭，不写 Advanced 导出 COMPLETED。

---

## 七、P6 Benchmark

源：`C:\Users\12\Desktop\尼奈早稻机VLOG.mp4`

- 3840×2160
- 60000/1001 fps（约 59.94）
- duration **542.53s ≈ 9.04 min**
- size 1.36 GB

### 4K 原尺寸 Native（ASS burn-in，未缩放）

| clip | libx264 | h264_nvenc | hevc_nvenc | av1_nvenc |
|------|---------|------------|------------|-----------|
| 30s wall / × | 15.53s / 1.93× | **12.74s / 2.35×** | 13.54s / 2.22× | 14.37s / 2.09× |
| 2min | 56.28s / 2.13× | **50.88s / 2.36×** | 53.43s / 2.25× | 52.45s / 2.29× |
| 3min 范围 | 85.63s / 2.10× | **77.17s / 2.33×** | 79.61s / 2.26× | 80.50s / 2.24× |

NVENC 利用率约 48–50%，GPU 3D 约 11%。4K60 + libass 是 CPU/滤镜瓶颈，编码器没吃满。所以 4K Native 上 NVENC 只比 veryfast x264 快约 10%，**不能**再用 2 秒黑场得出「NVENC 更慢」。

3min H.264 NVENC 输出 1.64 GB（CQ23 / 4K60）；HEVC 0.71 GB。HEVC 体积约 H.264 的 43%，速度几乎一样。

### 1080p30 缩放（同一 30s 真实片段）

| encoder | wall | realtime | size |
|---------|------|----------|------|
| libx264 | 5.28s | 5.68× | 32.8 MB |
| h264_nvenc | 4.26s | 7.04× | 39.1 MB |
| **hevc_nvenc** | **4.10s** | **7.31×** | **30.8 MB** |
| av1_nvenc | 4.15s | 7.23× | 39.3 MB |

缩到 1080p 后 NVENC 优势明显。

### 9 分钟为什么会耗时 X 分钟

按本机实测外推 **整段 542.5s Native**：

| 设定 | 公式 | 估计 wall |
|------|------|-----------|
| 4K60 + H.264 NVENC | 542.5 / 2.33 | **≈ 3.9 min** |
| 4K60 + libx264 | 542.5 / 2.10 | ≈ 4.3 min |
| 1080p30 + H.264 NVENC | 542.5 / 7.04 | **≈ 1.3 min** |
| 1080p30 + HEVC NVENC | 542.5 / 7.31 | ≈ 1.2 min |

用户截图里的 `655.1 MB / 耗时 01:45` 更接近 **1080p 档或裁过范围的 9 分钟工程**，不是 4K60 CQ23。4K60 全长 H.264 CQ23 会大得多（3 分钟已经 1.6 GB）。

若工程含 Advanced / Remotion：在上述 encode 之外还要加

1. Remotion overlay（Advanced 时间窗，P5.2 已改成不当整段）
2. ProRes 4444 中间文件
3. overlay composite
4. 最终 encode / mux

短片上 NVENC 初始化开销会被 Remotion 完全盖住。9 分钟 Advanced 的主因仍是 overlay pipeline，不是 NVENC。

### 产品推荐

| 场景 | 推荐 |
|------|------|
| 默认 / 兼容 | **H.264 NVENC** |
| 高质量或小体积 | **HEVC NVENC**（4K 上体积约一半，速度接近） |
| 高压缩 | **AV1 NVENC**（速度接近 HEVC，封装/播放器兼容性较差） |
| 无 GPU | **libx264** fallback（4K60+ASS 时差距不大，1080p 会明显更慢） |

不要只追速度：4K60 全长 H.264 文件会非常大。上传常用 1080p + HEVC NVENC。

---

## 八、P5 文本工具箱

保留原查找/替换 API（`replace_all` / `replace_next` 仍一次 undo）。

新增：

- Scope：当前字幕 / 选中 / 说话人 / 轨道 / 时间范围 / 全工程
- Options：大小写、全词、正则、仅正文、跳过锁定
- 预览后应用，不再盲替换
- 文本整理：中英标点、空白、轻停顿→空格 / 长停顿保留
- 词库 canonical 预览
- AI 清理：结构化 JSON，逐条接受/拒绝

真 API：`deepseek-v4-flash`

```
然后就是就是我们先过去看一下 → 然后我们先过去看一下  (0.90)
那个那个其实也还好 → 那个其实也还好  (0.90)
```

---

## 九、Remaining issues

1. **Advanced live Remotion 导出进度**未在本轮用短片重跑。代码不再伪造 65%，但缺一张真 Remotion 过程截图。
2. **Advanced 长片拆时**（Remotion / overlay / composite / encode / mux）仍待 live 数据。
3. **i18n 漏网**：工程库「导入工程 / 新建工程 / 继续创作」等已入库但未全部重拍；识别页部分运行时拼接句、方案下拉仍可能残留中文。
4. 导出页「运行详情」对比度已补 token，未单独重拍。
5. 未做视频轨 / Razor / Ripple / 录播爆点（按任务禁止）。

---

## 十、Acceptance matrix

| 项目 | 证据 | 状态 |
|------|------|------|
| Export 0→65 | `native-30s-progress.json` 首包 4.3%，无 65% 映射 | COMPLETED（Native）；Advanced live IN PROGRESS |
| Stage progress | 三张导出阶段截图 + JSONL 阶段序列 | COMPLETED |
| Result Card | `export-result-card.png` | COMPLETED |
| Mascot 兔耳 | `recognition-plum-header.png` | COMPLETED |
| Dark window controls | Plum header + Studio toolbar | COMPLETED |
| Advanced Settings theme | plum + warm | COMPLETED |
| i18n zh / en / ja | 真截图，产品名不翻译 | IN PROGRESS（仍有漏网） |
| Batch Replace | 真工程预览截图 | COMPLETED |
| AI Cleanup | 用户 DeepSeek 真调用 | COMPLETED |
| Undo | 单测一次 undo 恢复 | COMPLETED |
| NVENC | 真 FFmpeg job + nvidia-smi encoder ~50% | COMPLETED |
| long export benchmark | 30s / 2min / 3min 真 wall-clock + 9min 外推 | COMPLETED（Native）；Advanced 长片 IN PROGRESS |
