# 2026-10-18 字幕工作台：说话人管理与导出字幕窗口改版

## 一句话

用户反馈（第 8、10 项）：Studio 的“说话人管理”窗口（候选恢复 / 字幕样式两页、长说明、六列表格、十多个按钮）和“导出字幕”对话框（三个方框、一长串路径）都“太丑、不实用、操作效率低”。先给用户看了设计小样（两个窗口各三种），用户两边都选方案 A，并同意三项建议：用途立即生效、首页完成页一起换、有译文时加原文 / 译文 / 双语。现已按此重做；工程格式和识别结果 schema 不变。2026-10-18 02:17 换入日常 `daily-20261018-speaker-export`。

## Goal

1. 说话人管理：常用操作（改名、换颜色、试听、标为主要 / 游戏声 / 忽略、合并到另一位、设主播、隐藏）一步完成；少用的（MOSS 缓存、重新识别、按原始发言数整理、全部合并单轨、多选批量）收起来。
2. 导出字幕：格式有一句用途说明，说话人拆分用分段控件，保存位置显示短路径和“打开文件夹”，导出前能看到会产生哪些文件，导出后能直接打开文件夹。

## Non-goals

- 不改 `.2byteasr` 工程格式、识别结果 schema、`rebuild_selected_speakers` / `organize` 的语义、`export_subtitle_artifacts` / `export_language_layers` 的文件命名与回读验证。
- 不改 `studio_ui.py` / `studio_workspace.py`（启动本会话的会话正在改）；入口 `_open_speaker_manager`、工具栏按钮不动。
- 不改样式页文件。
- 不打包进日常（进日常前先问用户）。

## Acceptance criteria 与结果

1. ✅ 原有每个控件的功能在新界面都有对应位置（对照表见小样第三节）：名称提交时机（Enter / 失焦 / 换卡 / 关闭，输入法组字中不提交，空名保留原名）、颜色、默认样式（⋯ 菜单）、显示 / 隐藏、主播、试听、候选用途与缓存重建、合并、把选中字幕归给此人、仅保留、批量整理五种动作、全部合并单轨、门槛整理、筛选与全选 / 取消 / 反选、Delete / Ctrl+A（多选模式）、选择 MOSS 缓存、重新识别。
2. ✅ 所有改动走撤销命令；对话框里 Ctrl+Z / Ctrl+Y 直接撤销、重做。
3. ✅ 导出对话框：四种格式、三种说话人方式、三种保存位置与自定义文件夹、记住上次选择照旧；新增文件预览、打开文件夹、结果页；有译文时可选语言层。
4. ✅ 测试：改写 `test_speaker_name_editor.py`（5）、`test_speaker_manager.py`（1）；新增 `test_speaker_role_apply.py`（7）、`test_speaker_manager_cards.py`（10）、`test_subtitle_export_dialog.py`（7）；`test_p8c_r5_closure.py` 里的导出对话框用例照旧通过。
5. ✅ 新字符串 114 条补齐 en / ja / ko（`scripts/i18n_locales.py add`）与 zh-Hant（只对新键用 `make_zh_hant.converter()`，没有整份重生成）；`i18n_locales.py check` ok。
6. ✅ 私有桌面源码运行真实窗口（`tmp/speaker-export-20261018/visual_driver.py`，隔离数据根、60 秒带声音的合成视频、三位匿名说话人的 Filetrans 式工程），葡萄夜幕、暖色各 32 项检查全过（`final-grape` / `final-warm`），繁体界面 32 项也全过（`run4-grape-hant`）。实际走过：真实工具栏按钮打开说话人管理（模态）→ ▶ 试听（约 3 秒后自己停）→ S03 标游戏声、S01 / S02 标主要 → 改名（输入法式插入 + Enter）→ 色点菜单换色 → ⋯ 菜单 → 多选与更多工具；真实「导出字幕」按钮 → 选 SRT/ASS/TXT、两种都要、视频旁边 → 改到其他文件夹 → 导出 12 个文件并读回（合并文件 14 条、主播文件 7 条且不含阿凯）→ 结果页；首页完成页对话框导出 2 个分人 SRT 并读回。

## Current state（动手前）

- `studio/studio_speaker_manager.py`（911 行）：两页 `QTabWidget`。“候选恢复”页一行一个原始标签（显示名 / 标签、段数 / 时长、前 6 个起点、最长 3 段原文、用途下拉、试听），用途只暂存，按“应用选择并从缓存重建轨道”才整体 `rebuild_selected_speakers`。“字幕样式”页其实是说话人整理：勾选表格、筛选、批量按钮、门槛，下方编辑区要按“应用颜色与样式”。
- `exports/studio_export_ui.py` 的 `SubtitleExportDialog`：三个 QGroupBox；`studio_ass_flow.export_subtitles` 在对话框关闭后导出、弹信息框。首页完成页 `CompletionExportDialog` 是另一套（勾选列表 + 下拉 + 文件名），不共用。

## Decisions

- **用途立即生效，但不用整体重建。** `rebuild_selected_speakers` 每次按全部标签从 `cue_cache` 重建：删掉的字幕会回来，手动改过归属的字幕会被拉回原标签。旧界面只在最后按一次“应用”时发生；每次点击都这样做就危险。新增 `speaker_recovery.apply_candidate_role(project, snapshot, label, role)`：只移动这个标签“自己轨道上的字幕 + 按旧用途送到别处且仍在那里的缓存字幕”；忽略时把当时轨道上的字幕（不含已删）存进 `cue_cache`，选回来原样恢复；用 `RecoverSpeakersCommand` 一步撤销。`candidate_destination` 说明每种用途的字幕在哪条轨（`merge:` 链式跟随目标）。
- 合并到另一个仍有自己轨道的识别标签记为 `merge:<标签>`（目标可以是待确认，不要求先设主要）；合并到非识别标签的说话人仍走 `organization_command('merge')`。
- 只有“选择本素材 MOSS 缓存…”读入、工程里还没有候选记录的旧工程，保留“先选用途、再整体重建”（横幅里的「从缓存重建轨道」），因为那种标签可能没有字幕缓存、需要从 MOSS 原文生成。
- 匿名来源（Filetrans / Nemotron / native / DiariZen）里再点一次已选的用途回到“待确认”；非匿名 MOSS 没有待确认轨，不允许回去。“主要”同时设主播，与旧的整体重建一致。
- 导出：工作台用 `export_on_accept=True`，对话框自己写入并显示结果页；默认 `False` 保持旧接口（`selected_options()` / `selected_destination()`），供脚本化验收使用。首页完成页仍在选文件夹后导出并关闭（完成页本来就列出文件和“打开字幕结果”）。
- `representative_row` 改用按起点排序加二分的窗口计算重叠，结果与原逐对计算完全相同（随机 600 段测试逐一比对），长录播打开卡片不卡。
- 说明文字只留一行提示条（可“知道了”），原来的长说明放进提示条的鼠标提示。

## Findings

- 改前快照 `084636ab`（00:34）含原版文件；用它做了轻量基线副本（只换回本轮文件），以下失败在基线上数目完全相同，与本轮无关：`test_alternate_dialogue_coverage`（2）、`test_completion_recovery`（2）、`test_fast_speaker_policy`（1）、`test_nemotron_integration`（2）、`test_p74_workflow_completion`（1）、`test_round38_diarization_speakers`（1）、`test_speaker_task_closure`（3，`nemotron_diarization` 导入路径）、`test_export_field_layout`（1，导出页预览横向滚动）、`test_p8c_r5_closure`（2，另有一项在基线上同样访问冲突崩溃）。
- 合成工程里 `GAME_BACKGROUND` 的默认颜色与第二位说话人相同（`_speaker_color` 按 ID 哈希取 5 色调色板），时间轴原本如此，未改。
- `scripts/verify_speaker_layout_headed.py`、`verify_confirmed_speakers_headed.py`、`verify_speaker_recovery_headed.py` 按旧表格驱动，新版不能直接用（已在 `docs/VERIFICATION.md` 注明）；四个仍在用的 acceptance 场景（`cut_range_frame_audit`、`single_track_recognition_audit`、`config_audio_fidelity_audit`、`five_fix_ui_audit`）已改成新控件。
- 驱动程序踩到：`quick_start` 会把驱动自己的命令行参数当素材导入并弹“素材导入”警告，需在启动前清掉 `sys.argv`。

## Blockers

- 无。用户经上层会话授权打包进日常（“等这些项目完成后就允许都打包到日常入口”）。

## Progress

- 2026-10-18 00:3x：读完两个窗口和底层逻辑；发布设计小样（https://claude.ai/artifact/Q81zCBSBoPeWGwby8FCahk）。
- 用户选定：两个窗口都用 A；用途立即生效、首页完成页一起换、有译文时加语言层。
- 实现 `apply_candidate_role` 与测试 → 卡片版说话人管理（`studio_speaker_cards.py` + 重写 `studio_speaker_manager.py`）→ 导出部件（`subtitle_export_widgets.py`）+ 新 `SubtitleExportDialog` + `planned_subtitle_files` + 新 `CompletionExportDialog` → 四语 locales → 私有桌面真实窗口（两种主题 + 繁体）→ 文档。
- 2026-10-18 01:52：完成，计划移入 completed；本地分支 `claude/speaker-export-20261018` 提交本轮文件。
- 2026-10-18 02:17：换入日常 `daily-20261018-speaker-export`（叠在 home-model-cards build-r2 上，EXE `2949d172…`；配方 `tmp/daily-20261018-speaker-export/daily.py`，补了冻结 EXE 能跑的验收场景 `speaker-export` 与 `scripts/verify_speaker_export_headed.py`）。候选 EXE：葡萄夜幕 / 暖色 / 暖色繁体各 33 项、空白工程 36 项通过；打包对比只差本轮模块；换入后 dist EXE 再跑葡萄夜幕 33 项通过。交付说明 `releases/local-daily-20261018-speaker-export/README.zh-CN.md`。
