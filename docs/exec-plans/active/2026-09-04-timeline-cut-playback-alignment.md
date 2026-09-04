# 2026-09-04 剪辑对位与播放流畅性轮（第三十轮）

## Goal

用户把"剪辑"做好：剪切视频素材后**内容对位正确**（删掉 1 小时视频的前 55 分钟，
剩下的 5 分钟必须是素材 55~60 分钟，而不是素材 0~5 分钟），且剪切后**播放流畅**
（不出现无法播放/卡顿/不断循环/跳到结尾反复卡顿）。

## 现象与根因（已定位）

用户两条反馈对应同一条根因链——**mpv 画布时钟的时间域被时间轴总长污染**：

1. **主根因（内容错位 + seek 乒乓）**：`_refresh_edit_playback_state`
   （`studio_video_flow.py:683-685`）把 `video._duration/_duration_override`
   覆写为**时间轴总长**（剪头后=5min），而 mpv 画布的时钟/seek 钳制/EOF 判断
   全部在**源时间域**（60min 素材；`MpvCanvas.seek` 的 `_clamp_position`、
   `_reconcile_position` 的 `at_end`）。剪头后：
   - `_sequence_changed → _seek(timeline 0)` 映射出源 55min → **被钳到源 5min**；
   - mpv 停在源 5min（已删除区域）→ `_position_changed` 的越界自动 seek
     把它推向源 55min → 又被钳回 5min —— **乒乓在源 0~5min 区域**，
     用户看到"剩下的五分钟是素材 0~5 分"。
2. **假 EOF（跳结尾卡顿/无法播放）**：mpv 源位置 55min 被钳到 5min=override 时长
   → `at_end`/`_visual_tick` 每拍判 EOF → `position_changed` 停发、播头冻在结尾；
   `_toggle_playback` EOF 分支 `video.seek(0.0)`（源域 0，已被删）→ 再次触发
   越界追逐 = "跳到结尾不断卡顿 / 不断循环"。
3. **工程打开错位**：`studio_project_controller.py:698` `restore_seconds =
   playhead_ms/1000` 把时间轴播头当源秒数喂给 mpv（mapped 工程打开先闪源 0 内容）。
4. **删除尾段继续播**：多段剪辑时 mpv 播过最后一段 `source_out` 后没有
   "无下一段"分支，继续播被删尾段、播头冻结。

## Non-goals

- 不改 EditSequence/`.2byteasr` schema、Export 链（`export_source_slices` 本就按
  源切片，正确）。
- 不切换到 mpv EDL 播放模型（`write_mpv_edl` 保持无人调用；seek 边界模型修域即可）。
- 不动副轨 VideoClip 裁剪语义（V2+ 拖柄走 `clip_time_mapper`，模型正确）。

## Acceptance criteria（全部达成 ✅）

- [x] mapped（非线性）序列下 `video._duration_override == 0` 且画布时长回到
      源时长；线性序列维持时间轴总长 override（p74 存量断言不破）。
- [x] 剪头后 `_seek(0)`（时间轴 0）实际 seek 到**首保留段 source_in**（≠0）。
- [x] mpv 位置落在被删区间 → 自动桥接 seek 到下一段 source_in；越过最后一段
      source_out → 暂停+EOF+播头钉时间轴末尾（不再播删除尾段）。
- [x] EOF 后按播放 → 从时间轴 0（映射到保留段头）重播，不再 `seek(0.0)` 源域。
- [x] 打开 mapped 工程：mpv 初始装载位置=播头映射后的源位置。
- [x] headed（真实合成视频 60s+音轨）：剪头 30s→mpv 落源 30.00、播头 0、播放
      源位置全程 ≥29.0（不进删除区）、播头单调+1.02x 实时率、timeline seek 15s
      →源 45.00、时间轴末播头精确停 30000、EOF 重播回源 30.00、中段删除跨切点
      源 40→45 桥接且播头连续（backward ≤183ms）、保存重开恢复映射位置
      （源 35.00/播头 5000）——**24/24 PASS**。
- [x] 新增单测 9 项全绿 + 相关回归（p74/p8a×4/playback 系列/p6/p71/p72/
      studio_mpv/p66 共 164 项）与 HEAD 基线一致（存量失败均有 KI+stash 对照）。

## Tasks

- T1 `_refresh_edit_playback_state`：线性模式维持 override=时间轴总长；
   非线性（mapped）模式 override 清零、`_duration` 置 `sequence.source_duration_ms`
   （mpv observe 兜底）。
- T2 `_toggle_playback` EOF 分支改 `self._seek(0.0)`（时间轴域映射）。
- T3 `_position_changed` mapped 分支：无下一段且已过末段 source_out → 暂停+EOF+
   播头钉末尾。
- T4 工程打开 `restore_seconds` 经 `timeline_to_source` 映射（helper 放
   `studio_sequence_mapper`）。
- T5 `_jump` 的 `_prepare_visual_route_for_time` 时间域修正（源→时间轴）。
- T6 单测 `tests/test_round30_timeline_cut_playback.py`。
- T7 headed `scripts/verify_round30_cut_playback_headed.py`。

## Verification strategy

- 单测 offscreen：剪头序列的状态刷新域、seek 映射、越界桥接、过尾段暂停、
  EOF 重播、restore 映射；线性路径回归锁定。
- headed：ffmpeg 合成 60s testsrc 视频 → 开工程 → 剃刀+删除剪掉前 30s →
  断言 mpv time-pos ∈ [30,60]、UI 播头 0..30s 前进、跨切点（中段再删一块）自动
  跳段、到时间轴末尾 EOF 暂停、按播放从保留段头重播；采样帧间隔看流畅性。

## Decisions

- mpv 画布在主轨（primary route）下时钟=**源时间域**（`set_project_time_mapping`
  仅 multitrack 副轨启用）；因此画布 duration/clamp/EOF/seek 门控种子/pending
  显示必须全部同域。时间轴总长只属于 UI 层（slider/播头/`timeline_duration_ms`）。
- 跨切点播放保留"越界自动 seek 桥接"（约 20-40ms 内完成），不上 EDL。
- 追加修复（headed 首轮暴露）：T6′ `MpvCanvas.seek` 主轨下用**源目标**种子
  seek 门控（multitrack 才用 project_ms）；T7′ `_position_changed` 的
  exact_seek_pending 显示分支在 mapped 模式把源域目标映射回时间轴。

## Findings

- headed 首轮 20/24 暴露**第六、七个根因**（同族时间域问题，单测桩测不出来）：
  - **seek 门控种子域错位**：`MpvCanvas.seek(project_ms=...)` 无条件用 project ms
    种子 `begin_seek`，而主轨时钟/观测是源域 → ack 门（±40ms 容差）把所有观测
    拒收满 `SEEK_ACK_TIMEOUT_MS=2500ms` → 播头冻结在乐观值后突跳（headed 实测
    rate=1040ms/s 假速率+backward 2683ms；"播头钉 28500 不动"直到 EOF）。
  - **pending 显示分支泄漏源毫秒**：越界桥接 seek（无 project_ms）种子=源 45000，
    `_position_changed` 的 exact_seek_pending 分支把 `_seek_target_ms` 原样当播头
    → 播头闪现 45000 再跌回 10000（headed 实测 backward 35102ms）。
- 修复后 headed 采样：播头单调（max backward 186ms）、实时率 1018ms/s≈1.02x、
  跨切点播头连续（backward 150-183ms）而源位置 40→45 跳变、时间轴末播头精确
  停在 30000。
- 9 文件组合批（117 项）全过但 pytest 退出码 127（summary 后 teardown 崩）——
  stash 对照 HEAD 同现象 → 存量组合崩溃家族，与本轮无关。
- `test_studio_ui::test_selected_style_scope_isolated_from_unselected_cues` 失败
  已在 KI（2026-09-03 记录），stash 复现确认存量。

## Verification（已执行）

- 单测 `tests/test_round30_timeline_cut_playback.py` **9/9 绿**：mapped 域守护、
  线性 override 锁定、timeline 0 seek→源 30s、删除区桥接、过尾段暂停+EOF+
  播头钉末尾、EOF 重播映射、restore 映射（含双段）、seek 种子域（主轨源域/
  multitrack 项目域）、pending 显示映射。
- 回归：p74/p8a×4/playback_clock/playback_lifecycle/round13/p6_stage/p71/p72/
  studio_mpv **117 绿** + p66/p8a 审计 **47 绿**；test_studio_ui 1 存量失败
  （KI 已录）+整文件顺序崩溃（已知）；组合 teardown 127 为 HEAD 同款存量。
- headed `scripts/verify_round30_cut_playback_headed.py`（真 mpv 子进程+合成
  60s 视频+音轨）**24/24 PASS**。

## Progress

- 2026-09-04 全部任务完成：T1-T7（T6=9 项单测、T7=headed 24/24）。
- 2026-09-04 EXE 重建入位 dist：staging 增量 149s（identity=5dce367 Dirty=False、
  382 源文件、1342.9MB/15631 文件）→ argv 开 webTheme 工程（tmp/webtest/
  round30-smoke.2byteproj）跑满 120s 冒烟（存活+标题正常+缓存 482.3MB 稳定+
  CloseMainWindow 干净退出）→ frozen identity 复核 → swap → 18s 冷启动复验全过。
  二十九/三十/CLI 登录三轮修复随包。

## Blockers

- 无。待用户真机验证（真实长视频剪头/剪中/撤销）。
