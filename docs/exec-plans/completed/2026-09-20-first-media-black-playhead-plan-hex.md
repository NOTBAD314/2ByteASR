# 2026-09-20II 首媒体黑屏/初始位置 + 识别方案记忆 + HEX 输入 四修

## Goal
1. P0 新工程首次拖入视频不黑屏（换绑风暴根治，非碰运气时序）。
2. P0 空工程首媒体从 00:00:00 原子加载出第一帧。
3. P1 主页识别方案记住上次实际选择。
4. P1 颜色选择器 HEX 输入编辑/提交分离，不被打断。

## 根因（全部实锤）

### 1+2 黑屏与 8.589s 初始位置（用户日志取证 studio-open.log）
- **位置来源**：`dropEvent` 对已有工程用落点 x 换算/当前 playhead 作为插入位置；空工程首媒体
  也走该逻辑（用户把文件丢到时间轴区域 → 8.589s/4457ms 均为落点换算，未命名工程17实录
  `VIDEO_PREVIEW_REBIND project_ms=4457`）。
- **黑屏机制**（playback-audit 会话实录）：FLV 拖入 → `video.load(原始)`（未完成）→ 代理缓存
  命中立即 `_activate_multitrack_preview` 换绑 optimized.mp4（loadfile#2 replace 打断#1）→
  13.4s 后 continuous.mkv 就绪再换绑（loadfile#3 打断#2）→ mpv 三次加载全被打断，
  `observed_media_ms` 恒 0、无 MPV_FIRST_FRAME → 黑屏 18s+。偶发 = 代理缓存是否命中。
- 另：`TimelineWidget.set_project()` 从不重置 playhead_ms（跨工程残留污染源，防御性一并修）。

### 3 识别方案回 Qwen
- last_selected_profile_id 只在 `_project_profile_selected`（combo 显式切换）mark_used 时更新；
  新建方案/另存方案 apply 用 mark_used=False 不落 last_selected。
- 进 Studio 打开工程时 `ready()` 回灌工程 studio_state.profile_id（mark_used=False）——combo 被
  工程方案占据，返回主页仍显示工程方案（Qwen），用户感知"总回 Qwen"。用户规则：主页=全局上次
  使用；工程打开时=工程方案（临时）；返回主页恢复全局。

### 4 HEX 输入被打断
- ColorPickerWidget 本身正确（editingFinished 提交、无效恢复）——offscreen 单控件逐字符实测无重写。
- 真凶：`_focus_watchdog_tick`（studio_ui.py 每 2s）：对话框打开时 `activeWindow is not 主窗` 且
  `_editing_has_focus()` 因 `self.isAncestorOf(对话框hex框)=False` 判 False →
  `_reclaim_window_focus()` 抢焦点 → 对话框 QLineEdit 失焦 → editingFinished 以中间态触发 →
  无效 → 恢复上一合法值 → 用户输入被"纠正"（若上一合法是深色即"变黑"）。每 2s 一次 →
  "几乎无法键入"。

## 方案

### 媒体（1+2）
- `dropEvent`：工程 media_pool 与 video_tracks 全空（首媒体）→ position=0、track=""（忽略落点）。
- `_media_ingest_ready` primary 首媒体：`video.load(path, "", start_seconds=0.0)`（原子
  loadfile+start，杜绝裸 load+事后 racy seek）；打 `MEDIA_FIRST_LOAD`/`PLAYER_INITIAL_SEEK`
  结构化日志（PLAYER_FILE_LOADED/PLAYER_FIRST_FRAME=既有 MPV_FILE_LOADED/MPV_FIRST_FRAME）。
  首媒体同时 `timeline.set_playhead(0)`。
- **换绑风暴门**：`_activate_multitrack_preview` switched→不同源 且画布 `MEDIA_OPENING` 且
  `_startup_play_requested`（正在加载真文件）→ 不立即换绑，登记 `_deferred_source_rebind`，
  trace `VIDEO_REBIND_DEFERRED`；画布 `_set_startup_state`→READY 时 singleShot 重跑
  `_sync_multitrack_preview_at(playhead)`（切源继承 position/pause/rate 由
  switch_media_at_async 既有逻辑保证）。gap 恢复（_media_attached=False）不受门影响。
- `TimelineWidget.set_project`：工程身份变化时 playhead_ms=0、visible_start_ms=0
  （打开已存工程后 hydration 的 set_playhead(saved) 仍恢复 35s，顺序已验证）。

### 识别方案（3）
- `_new_project_profile`/`_save_project_profile_as`/`_update_project_profile` 后
  `set_last_selected(profile.id)`（用户显式创建/更新=选择）。
- `_return_to_settings`（返回主页）：若全局 last_selected 存在且 ≠ 当前 combo 显示 →
  重应用全局方案（mark_used=False，不动工程绑定）。
- 优先级定案：工程明确保存方案（进该工程时）> 全局上次使用（主页/返回主页/启动）> 有效默认；
  方案删除 → combo 回"自定义方案"，不静默映射。

### HEX（4）
- 看门狗：`_focus_watchdog_tick` 增加 `QApplication.activeModalWindow() is not None → return`；
  `_editing_has_focus` 改为"焦点在本应用任意顶层窗口的可编辑控件"即视为编辑中（去掉
  isAncestorOf 主窗限制）。
- ColorPickerWidget：textChanged 仅在完整合法 HEX 时即时预览（_publish）；`_sync_fields` 对
  hex_edit 用 blockSignals+等值兼容检查（不重写用户正编辑的等价文本，无递归无光标跳）；
  提交非法 → 恢复上一合法 + 红边框/tooltip 轻提示（下次输入清除）；透明度不触碰 RGB 文本
  （现状保持）。

## Acceptance criteria（全部达成）
- [x] 用户日志三类证据取证（REBIND project_ms=4457 落点换算 / 换绑风暴 18s+ 黑屏
  （原FLV→optimized.mp4→continuous.mkv 三连打断）/ 看门狗抢焦点代码级）
- [x] Test 1-14：tests/test_first_media_plan_hex_round.py 15 项全绿
- [x] headed 10×新工程：MP4 10/10 与 FLV 10/10 全零黑屏（亮度 125+）、
  time-pos=0（FLV 0.023s 为精确落帧正常值）、startup READY
- [x] 已存工程 35s 恢复回归（顺序验证：set_project 重置在前、hydration 恢复在后）
- [x] 方案 B：选择→工程方案占据→返回主页恢复 B→重启仍 B（真实窗口验证）
- [x] HEX：手敲 #FF7100 全程无重写（真窗口+看门狗激活，5s 跨 tick 零抢焦点）；
  Enter 提交；#GG123 非法恢复上一合法+红框
- [x] EXE=a59d5e6（SourceSHA 6c61d70b，713 输入）入位 dist；frozen 冒烟
  --runtime-fixes-audit ok=true

## Current state
已完成交付（HEAD a59d5e6；1b1e48d/7a0b526/f16d259/c5b8770/a59d5e6 五提交；
其中 studio_project_flow/studio_media_flow 首媒体部分被并行会话 d3b8adf 卷入提交、
增量由 a59d5e6 补齐）。已知无关失败（HEAD 既有、非本轮）：test_p62 双波形、
test_playback_lifecycle×2（FakeActor set_speed）、test_p213 style_scope 默认值
（并行 agent 域）。

## Decisions
- 换绑门只在 MEDIA_OPENING+startup_play_requested 生效：不碰 EOF/gap 恢复链（那些依赖
  _media_attached=False 的强制换绑）。
- 不重构 proxy 系统（用户要求）：门是消费端（预览绑定）级别的最小修复。
- 首媒体判定用 media_pool/video_tracks 双空（比 media.path 更稳：重选媒体=replace 走原逻辑）。

## Blockers
- 无。
