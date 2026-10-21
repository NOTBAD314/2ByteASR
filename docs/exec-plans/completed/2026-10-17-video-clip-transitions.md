# 2026-10-17：视频片段之间的电影感转场（推移模糊、甩镜、缩放模糊、闪白、色散故障、拉伸）

## 结果先看这里

2026-10-17 晚。**以前**：工作台的视频转场只有一种“交叉溶解”（加片段首尾淡入淡出）；属性面板只能改时长。**现在**：同轨两个片段之间的接缝可以选七种效果——交叉溶解、推移模糊、甩镜、缩放模糊、闪白（或闪黑）、色散故障、拉伸；推移和甩镜有 ←→↑↓ 方向，拉伸有横向 / 纵向，强度 50%–150%。视频工具页「转场」框里是带动画的效果卡片（名称在图片下方单独一行，不被画面盖住），可「设为默认」，以后 Ctrl+D / 「应用默认转场」就用它；工具栏「转场 → 视频 → 应用转场效果」可直接选。时间轴上的转场框挪到片段底部，不再盖住片段名称，框里画一个效果小图形。暂停、拖动、播放、压制成片用同一份画法，画面一致。片段首尾仍是淡入淡出，音频仍是恒定功率交叉淡化。

**实际检查**：新单元测试 14 项（含 FFmpeg 实际导出的接缝帧）；私有桌面真实窗口两种主题（葡萄夜幕 38 项含 7 种效果的生产导出对照、暖色 36 项）全部通过，预览画面与成片同一时刻平均差 1.6/255 以内；播放经过甩镜时合成耗时 p95 约 6–13 ms；相关 36 个测试文件逐个运行，与改前同样的旧失败之外没有新失败（见 Progress）。**没做**：打包、换日常、macOS；你还没看过效果；单帧“保存当前帧”不画转场（以前就这样，记在[已知问题](../../KNOWN_ISSUES.md)）。

Film Impact 是 Premiere/DaVinci 的商业闭源插件：没有拷贝它的代码、预设或名称，只按通用视觉手法自己实现。

## Goal

用户（中文游戏实况作者）喜欢 Film Impact 一类转场的冲击感。字幕的“电影感”动效已在 2026-10-17 完成（本地分支 `claude/motion-catalog-20261017`）；这一轮针对**视频片段之间**：在现有交叉溶解之外加入推移模糊、甩镜、缩放模糊、闪白、色散故障、拉伸；预览（暂停与播放中）和压制成片画出来一样；属性面板能选效果、方向、强度、时长，Ctrl+D 套用的默认效果可以改。

## Non-goals

- 不带入 Film Impact 的任何代码、预设、名称或素材。
- 不走 FFmpeg `xfade`；不写 GPU 着色器。
- 不做跨轨转场（V1 片段接 V2 片段），仍只支持同一轨相邻片段；片段首尾仍是淡入淡出。
- 音频不加音效；音频转场不变。
- 不改 `.2byteasr` 工程格式版本、识别结果、设置格式；新增的两个可选字段经用户同意（见 Decisions）。
- 不打包、不换日常、不发布。

## Acceptance criteria（结果）

1. ✅ 七种效果在暂停、拖动、播放时都看得到；同一时刻预览与成片一致（真实窗口 7 种 × 3 个时刻，平均差 ≤ 1.6/255；色散同一时刻画法相同）。
2. ✅ 旧的交叉溶解、淡入淡出走原来的绘制代码；`transition_gain` 对旧包络结果相同（单元测试逐点对照），FFmpeg 实际导出溶解中点为 50% 混合；`tests/test_studio_selection_transitions.py` 结果与改前相同（13 过、1 项旧失败：截图目录不存在）。
3. ✅ 效果、方向、强度在保存重开、撤销重做、剃刀切开后保留；没有 `look` 的旧工程照常。
4. ✅ 旧版兼容：0.7.5 的转场代码与本轮改前完全相同；用它对带 `look` 的记录对齐一次，`look` 原样保留、按溶解取样；新代码遇到不认识的效果也按溶解播放、改时长不丢。
5. ✅ 面板：七张卡片、方向（只显示该效果可用的）、强度、时长、设为默认、删除；菜单与 Ctrl+D 用默认效果；时间轴框可看出效果；1100×720 窄窗口卡片换行不溢出；葡萄夜幕与暖色两种主题都看过；卡片名称与图片不重叠、不截断（真实窗口检查项）。新文字有英 / 日 / 韩翻译，繁中用运行时转换（见 Findings）。
6. ✅ 性能：本机离屏逐点测整段转场（两层，`tmp/video-transitions-20261017/sweep_cost.py`）：预览尺寸约 1000×560 最慢一帧约 8 ms，1080p 最慢约 19 ms；完整程序（主窗口在、隐藏）里播放经过甩镜时合成 p95 4.2 ms。导出只在转场窗口内每帧多画这一次。
7. ✅ 私有桌面真实窗口与成片抽帧已做；作者看过的画面见 Progress。**你满意与否未知**——尚未给你看。

## Decisions

- 2026-10-17 21:35 你确认：“add the optional look field and a default look setting, and build all six transitions for cuts between clips only (clip start/end keep the current fades)”。即方案 A（六种全做）、存法 S1（视频接缝记录可选 `look`，另存 `default_video_transition_look`）、只做接缝。
- 2026-10-17 晚你补充：“轉場本身的文本描述可讀性要高，不能被這轉場本身給覆蓋住了”。处理：效果卡片名称放在图片下方单独一行（12 px、加粗），卡片高度用本页样式固定，避免全局按钮样式把卡片压扁后名字压在动画上；时间轴转场框从片段顶部挪到底部，不再盖住“blue.mp4”这类片段名称；真实窗口检查加了“名称与图片不重叠、完整显示”和“转场框在行的下半部”两项。
- 缩放模糊只做“推近”一种：“拉远”要把画面缩小，四周会露出黑边，要像剪辑软件那样镜像填边，每帧多画 9 倍，预览跑不动。
- 闪白、色散故障在中点直接切换（被全白 / 故障盖住）；缩放模糊、拉伸在中点前后约 6% 时长短暂叠化；拉伸不再横向拉长的同时纵向压扁（会露出上下黑边）。闪白、色散只作用在做转场的那一轨。
- 换效果时保留仍适用的方向和强度；方向不适用时用该效果的第一个方向。强度滑杆停下 250 ms 后提交，一次拖动一步撤销。
- 「设为默认」和默认区的下拉框写工程设置（与默认时长相同），不进撤销栈。
- 繁体中文不重新生成：`make_zh_hant.py` 会把别的会话手调过的繁中值改回 OpenCC 结果，而且工作区已有约 290 条别人加的字串同样在等；新字串在运行时由已有的逐字转换显示。
- 共享工作区：`twobyteasr/` 在当前分支上整体未被跟踪，改动前把要动的文件复制到 `tmp/video-transitions-20261017/baseline/`，用它对比自己的改动、发现并发修改；本轮不提交（按发起会话的要求）。

## Findings

- 现有转场：`studio_state['clip_transitions']`，`type` 被 `_constraint` 固定写回 `cross_dissolve`；预览每个播放头刻度重算层（`_apply_project_playhead_frame` → `_activate_multitrack_preview` → `_sync_video_compositor`），所以新效果不需要新的刷新机制。
- 原来三处画层循环（暂停合成、播放线程、导出）各写一遍；这次只在“有效果的层”改调共享的 `paint_with_effects`，只改透明度的层仍走原代码。
- 有视频转场时导出本来就整片逐帧合成（`export_filtergraph.simple_video_clips` 第 13 行），新效果没有改变导出路线或速度等级。随包 FFmpeg n9.0.2 有 `xfade`（60 种），没用，理由见 [ADR 0130](../../adr/0130-video-transition-looks-shared-painter-and-look-field.md)。
- Qt 绘制的两个坑：画笔透明度只有 8 位（1/24 变成 9/255），`CompositionMode_Plus` 先截断再乘透明度，所以“Plus + 透明度 1/n”的平均会偏暗、边缘 alpha 不对；一开始用的“逐次 SourceOver 平均”在部分覆盖的边缘与顺序有关，会出现一侧硬边。最后用 16 位缓冲、`DestinationIn` 精确乘 1/n 再 Plus 相加。
- 打包前在完整程序里（`--normal-entry`，主窗口在、隐藏）再跑一次，播放经过甩镜时合成 p95 20 ms，超过 16.7 ms。逐点测整段转场发现最慢的是开头和结尾（拖影只有几像素、却按接近原尺寸画 5–9 份），1080p 达 44 ms。改为：短于 2 像素不画；方向模糊每 3 个画布像素缩一个缓冲像素（最多 4 份，走 8 位）；缩放模糊按拖影长度缩小；缩小前先原尺寸画再面积平均（原来在绘制时直接缩小是双线性采样，大倍数缩小会漏像素、移动时闪）。之后完整程序 p95 4.2 ms、1080p 最慢 19 ms，效果对照表（`sheet-r2`）与之前一致；预览与成片平均差变为约 3/255（两边缓冲缩放倍数随分辨率不同）。
- 真实窗口第一次跑时，效果卡片被全局按钮样式压到很矮，名称压在动画上（你随后也指出了这一点）；按动效页的做法在本页样式里固定卡片尺寸后解决。
- Ctrl+D 没选片段时以“当前选中的轨”判断接缝，V1 被选中时 V2 上的接缝不算；这是原有行为，检查脚本改为先点一下 V2 上的片段。
- 撤销 / 重做后属性面板原来不会刷新（时长也一样）；现在跟着撤销栈刷新，不切换工具页。
- “保存当前帧”（`exports/frame_export.save_project_frame`）不读转场，原来交叉溶解也一样；记入[已知问题](../../KNOWN_ISSUES.md)，未改。
- 假设（未核实）：游戏实况大多从一整段录播里剪出，接缝两边有足够素材余量；余量不够时沿用原来的提示。

## Tasks

- [x] 调查现有转场、预览与导出画法、随包 FFmpeg；画法耗时实测；写方案并等你决定。
- [x] 数据：`normalize_look`、`default_look`、`set_transition(look=…)`（不传则保留）、`transition_windows` 的 `look` 包络。
- [x] 取样：`transition_effect` / `transition_fx_active`；`transition_gain` 改为取其透明度。
- [x] 画法：`playback/transition_looks.py`（`paint_with_effects`、`compose_pair`、`sample_frames`）；暂停合成、播放线程、导出三处接入；预览层带 `transition_fx`。
- [x] 界面：效果卡片、方向、强度、设为默认、默认区下拉框、菜单子项、时间轴图形与位置、撤销后刷新面板。
- [x] 翻译：英 / 日 / 韩 30 条（`i18n_locales.py add`，只在文件末尾追加）。
- [x] 测试：`tests/test_video_transition_looks.py`；真实窗口 `scripts/verify_video_transition_looks_headed.py` + `twobyteasr/acceptance/video_transition_looks_audit.py`；36 个相关测试文件改前改后对照。
- [x] 文档：[ADR 0130](../../adr/0130-video-transition-looks-shared-painter-and-look-field.md)、`architecture/studio.md` 新一节、`CODE_MAP.md`、`KNOWN_ISSUES.md`、`PROJECT_STATE.md`、`RECENT_CHANGES.md`、`VERIFICATION.md`。
- [ ] 你看效果（真实窗口截图、成片抽帧在下方证据目录）。
- [ ] 需要时：打包进日常（要你说）；“保存当前帧”画转场（另立一项）。

## Progress

- 2026-10-17 晚（调查）：写方案；画法可行性测试：`tmp/video-transitions-20261017/bench_transitions.py`。
- 2026-10-17 21:35 起（实现，按你的确认）：
  - 改动的文件（改前副本在 `tmp/video-transitions-20261017/baseline/`）：`twobyteasr/timeline/studio_transitions.py`、`twobyteasr/studio/studio_transition_ui.py`、`twobyteasr/studio/studio_video_flow.py`（三处小改）、`twobyteasr/studio/studio_timeline.py`（转场框位置与图形）、`twobyteasr/playback/video_compositor.py`、`twobyteasr/playback/video_composition_worker.py`、`twobyteasr/exports/video_export.py`、`twobyteasr/locales/{en,ja,ko}.json`（末尾追加 30 条）。新增：`twobyteasr/playback/transition_looks.py`、`twobyteasr/acceptance/video_transition_looks_audit.py`、`scripts/verify_video_transition_looks_headed.py`、`tests/test_video_transition_looks.py`。行尾与原文件一致（CRLF / LF 未翻转）。
  - 效果对照表（合成画面，七种效果 × 七个时刻）：`tmp/video-transitions-20261017/sheet/contact-sheet.png`；脚本 `look_sheet.py`。第一版发现推移的一侧硬边、缩放模糊分层、画面偏暗、拉伸露黑边，改后重看。
  - 真实窗口最终一轮 `tmp/video-transitions-20261017/headed-r5/`：`result-grape.json`（38 项，含 7 种效果 × 3 个时刻的预览与生产导出对照，最大平均差 1.60/255）、`result-warm.json`（36 项，不含导出）；截图 `*-02-push-panel.png`（面板）、`*-03-narrow.png`（1100×720）、`*-mpv-push.png` / `*-mpv-zoom_blur.png`（mpv 实际画面）、`*-timeline-marks.png`；预览画面 `grape-preview-<效果>-<毫秒>.png`、成片抽帧 `export-<效果>-<毫秒>.png`。作者逐张看过：面板两种主题、时间轴标记、mpv 的推移与缩放模糊、对照表。
  - 回归（每个文件单独一个 pytest 进程，`QT_QPA_PLATFORM=offscreen`；改前对照用 `tmp/video-transitions-20261017/baseline-root/`——同一份代码只把本轮改动的文件换回改前副本，确认导入的是旧模块）：36 个文件（所有引用转场 / 合成器 / 导出 / 时间轴转场画法的测试，加 `test_package_layout`、`test_i18n_round`）。改后失败的测试名在改前副本上**完全相同**：`test_studio_visual_performance` 1 项（词库扫描计时）、`test_studio_selection_transitions` 1 项（截图目录 `tmp/studio-workflow-20261004` 不存在）、`test_shuttle_rate_state` 3 项（桩工程没有 `media`）、`test_round45_drag_effects` 1 项、`test_p74b_production_workflow` 1 项、`test_config_audio_fidelity` 2 项、`test_i18n_round` 1 项（英文目录里 18 条仍含中文，改前改后都是 18，本轮新增的 30 条不含中文）。`test_studio_ui.py` 两边都在同一位置以 127 退出，退出前的通过 / 失败序列逐个相同。`test_p8c_r5_closure.py` 是[已知问题](../../KNOWN_ISSUES.md)里记的“构造主窗口卡住”，本轮也卡到超时。其余 26 个文件全部通过（含新文件 14 项、`test_video_graph_export` 12 项、`test_audio_output_workflow` 18 项）。记录：`regressions-after.txt`、`regressions-after-tail.txt`、`studio_ui-*.log`。
  - 原有真实窗口检查 `scripts/verify_selection_transitions_workflow.py`（框选、Ctrl+D、属性面板改时长、删除 / 撤销、预览与 8 秒成片七点像素、保存重开）在本轮代码上 43/43 通过：`tmp/video-transitions-20261017/selection-audit-r1/`。
  - 2026-10-17 22:3x 你说“打包进日常，先做候选、跑真实窗口检查再换入”。打包（`tmp/daily-20261017-video-transitions/`，脚本 `daily.py`）：基底是当时的日常 `daily-20261017-motion-catalog`（EXE `aa54b636…`，冻结源码仍是旧的平铺布局）；本轮未提交，所以用改前副本做三方合并的共同祖先，导入改成平铺路径（`scripts/module_moves.json` + 两个新模块），`git merge-file` 全部无冲突；翻译表只加本轮 30 条。所有改动文件里的 368 个内部引用都能解析。固定源码上相关 7 个测试文件与未改的日常源码结果相同（同一项旧失败、`test_studio_ui` 同样崩溃），新测试平铺版 14/14。PyInstaller 冻结、载荷扫描、Build Truth 通过；与日常逐包比较：只新增 `transition_looks`、`video_transition_looks_audit`，改动本轮 8 个模块和 3 个翻译表，其余模块与运行库相同。候选 EXE `2cc0e71b…` 在私有桌面、隔离数据下：转场 38 项（葡萄夜幕，含在 EXE 里实际压制七种效果并与预览对照，最大平均差 3.07/255；播放合成 p95 3.6 ms）、36 项（暖色，p95 4.5 ms）、空白工程 36 项、原有框选与转场 43 项，全部通过且正常退出。为在 EXE 里跑本轮检查，检查脚本加了 `--exe` / `--normal-entry`，验收入口加了场景 `video-transition-looks`。打包期间另一个会话（样式页背景）约好在本轮换入后再基于本轮打包。22:57:44 以“dist 仍是 `aa54b636`”为保护条件、等程序关闭 5 分钟后换入（18474 个文件、0 不一致），上一日常保存在 `releases/local-daily-20261017-video-transitions/previous-daily`。换入后从日常入口：转场 38 + 36 项、空白工程 36 项通过；原有框选与转场检查前两次第一项失败（工具栏重排到一半，见[已知问题](../../KNOWN_ISSUES.md)），第三次 43 项通过，同一份程序在候选目录、上一日常在同样条件下也都通过。交付说明：`releases/local-daily-20261017-video-transitions/README.zh-CN.md`。
  - 给你看的演示：`tmp/video-transitions-20261017/demo/transition-looks-reel.mp4`（16 秒，两段生成的动态画面每 2 秒切一次，每个接缝一种效果并用字幕写出名字，走生产导出），脚本 `demo_reel.py`；每个接缝一张静帧拼在 `demo/seams-sheet.png`。
