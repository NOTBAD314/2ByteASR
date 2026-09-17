# 2026-09-17 · 长FLV音画同步 + 识别后Studio刷新 + 模型列表会话稳定

## Goal

1. **P1 A/V 同步**：真实 4h 直播 FLV 从 1:38:22 起视频/音频/字幕错位——诊断根因，加 Media Timestamp
   Health Check、piecewise sync map、手动分段校正；字幕以音频(内容)时钟为准（用户 1.6）。
2. **P2 识别后刷新**：识别完成返回 Studio 无字幕、重进工程才出现——修数据交接链路的静默失败族，
   增量保留视图状态。
3. **P3 模型排序**：识别页下拉点击即置顶跳行——会话内排序稳定，重开才应用最近使用。

## 根因（2026-09-17 实测诊断）

- **素材**：`H:\record\...\2026-09-17 10-30-25 玩蓝色星原三测第1天！.flv`（4:02:33，18.4GB，60fps h264+aac48k）。
- 全量 packet 导出（155 万包）分析：**14 处 A/V 同位同时长 timestamp gap**（5902.5/5904.6/5906.2/5907.5/
  5913.2/5915.2/6722.4/6727.4/6737.5/6746.1/8897.5/12978.4/12994.6/12999.2s，时长 1~7.3s，累计 ≈45.1s）
  ——直播断流，录制器断流后**两路时间戳一起前跳**。
- 时间戳本身健康：PTS 基准分钟偏移全程 +13ms 恒定、video pts-dts 延迟全程 +34ms 恒定；
  内容时长互匹配（video 870537 帧/60fps=14508.9s；audio 680104×1024/48000=14508.9s）= 时间戳跨度−gap 总和。
  → **不属于 A 全局偏移/B 单路阶跃/C 漂移/D 单路缺数据**；是"联合时间轴空洞"。
- **错位机制**：mpv（master 时钟）按时间戳域走（含 45s 空洞）；而 ①ASR 音频提取=全文件连续解码（内容域，
  比时间戳轴短 45s）→字幕从 5902s 起每过一个洞落后 gap 之和；②音频引擎窗口 `-ss ts + atrim=duration`
  连续解码=内容时长→跨洞播放窗口内音频内容与 mpv 视频错开。1:38:22（5902.5s）正是第一个洞。
- 优化 MKV（用户 v1 缓存）**完整继承**同样 gap（窗口采样 5895%+30 实证，±20ms 一致）——`-copyts` 原样保留；
  MKV 索引化后窗口采样 <1s（AVSyncCheck 在优化副本上做的依据）。

## 方案

- **时钟/域**：工程时间轴=**音频内容域**（ASR cue、波形、音频 PCM 天然一致，零改动）；mpv 保持 master 但
  观测/seek 单点映射（`AVSyncMap.source_to_content / content_to_source`）。洞处映射后时钟自然停走 ~gap 秒
  （视频同时无帧=冻结，音频引擎跟时钟=一致），诚实呈现断流（用户 1.9）。
- **AVSyncMap**（新 `twobyteasr/avsync.py`）：洞列表→分段线性映射；`scan_timestamp_gaps()` 用 ffprobe
  packet 流（不解码）在**优化副本**上单次顺序读后台扫描，缓存 `sync-map.json` 于优化副本旁；
  `[AVSyncCheck]` trace（status/type/event_time/estimated_offset）。健康 FLV=恒等映射，零行为差异。
- **手动校正**（1.10）：`av_sync_overrides`（content 域 at_ms+offset_ms）存 project.studio_state，
  叠加在自动 map 上；Studio 视频面板"音画同步"入口。
- **P2**：readiness gate fail/cancel 加 trace+（识别交接场景）任务通知+`_pending_recognition_reload`
  重试；`edited_during_run` 改用 undo 栈计数（自动保存不再误判）；交接重载保留 playhead/zoom/scroll/selection；
  `[StudioSubtitleRefresh]` trace。
- **P3**：`FramelessPopupCombo.selectedFirst` 改为 widget 生命周期内只置顶一次（首次打开），
  会话内列表稳定，重建/下次启动按最近使用置顶；`[ASRModelOrder]` trace；更新 round40 断言。

## Non-goals

- 不重编码、不动 `-copyts`、不默认 genpts/CFR/aresample（用户 1.3/1.4/1.8 红线）。
- 不动 ASR 管线本体、识别质量、Studio 布局。
- 导出链（压制字幕烧录域映射）本轮只查注入点，若单点可加则加，否则记 KNOWN_ISSUES。

## Acceptance criteria

- [ ] avsync 单测：洞检测（联合/单路/无）、映射往返、override 叠加、恒等零影响、缓存命中。
- [ ] 真实 FLV：扫描产出 14 洞/45.1s，与手分析一致；[AVSyncCheck] 落 trace。
- [ ] 播放映射：map 生效时 mpv seek/观测经映射；无 map 行为与 HEAD 一致（回归）。
- [ ] P2 回归：mock ASR 完成→不重开工程断言 cue model/timeline>0（用户 2.5）；视图保留断言。
- [ ] P3 回归：A B C D 点 C 会话序不变、新实例 C 置顶。
- [ ] 上一轮 FLV 优化套件全绿（remux/waveform/LOD/冻结面不回归）。

## Progress

- 2026-09-17：根因诊断完成（见上）；plan 落盘。
- 2026-09-17 实施完成：
  - `avsync.py`（AVSyncMap/扫描器/持久化）、`indexed_media.sync_map()`（缓存+后台扫描+AVSyncCheck trace）、
    canvas 观测漏斗/seek/loadfile 映射、音频引擎命令构建器 `-ss` 翻译（payload 随管道过隔离进程）、
    `_maybe_apply_av_sync_map`/`_reset_av_sync_map`/`_av_sync_manual_correction`（主轨头右键）；
  - 真实文件验证：用户优化 MKV 扫描 **14.6s / 155万包 / 14 联合洞 / 45,244ms**，与手分析逐条一致；
    map 已复制入用户缓存 `seek/d7e9509b…/sync-map.json`（下次启动生效）；
  - P2：`STUDIO_OPEN_FAILED/CANCELLED` trace、识别交接芯片+`_pending_recognition_reload` 自动重试、
    edited 判定改 undo 计数、视图保留（playhead/zoom/scroll/selection）、`[StudioSubtitleRefresh]`；
  - P3：`selectedFirst` 一次性置顶 + `[ASRModelOrder]` + round40 断言更新；
  - 测试：`tests/test_avsync_subtitle_refresh_model_order.py` 10 项全绿（含真实 MainWindow 交接端到端），
    相关回归 163 过（1 失败=KI-35 HEAD 既有）；上一轮 FLV 优化套件全绿。
- 文档：studio.md 2026-09-17 II 节、PROJECT_STATE 顶条、KI-36（叠加轨/导出域映射未做）。
- 未做（明确）：EXE 未重建；真机播放验收待用户（map 已在缓存，重开工程即用）。
