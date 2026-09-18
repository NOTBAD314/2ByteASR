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


---

# 追加轮 2026-09-18 · 预设字幕消失 / 长FLV播放卡顿 / 剪辑助手体验

## 根因与修复

- **P0 字幕消失（renderer 层）**：真机日志+工程45实锤——web 主题预设把 3839 cue 全部翻到 advanced 路由，
  `_ass_preview_revision` 把 advanced cue **从 live ASS 编译剔除**（ass_event_count=0），逐 cue 等 web
  发布（CACHE_MISS 后 250~400ms），迟到/失败即"其它字幕消失、只有当前 cue 可见"；数据层全程完好。
  修复：①advanced cue 常驻 live ASS 轨（LIVE 近似兜底）；②所有权层 advanced 无帧时回退 NATIVE
  （复用既有 overlay-先撤/native-后恢复 防双渲染）；③[SubtitlePreset] 日志。
- **P0 播放卡顿**：①绑定确认——mpv 早已在 optimized（MEDIA_CLOCK_OWNER 日志），但连续播放期间永不
  换绑新工件（旧策略只在 pause/seek 时采纳）；②洞呈现——mpv 按时间戳走，1~7s 断流洞=真冻结。
  修复：**continuous playback proxy**——PyAV 包级 stream-copy remux，把联合洞从后续包时间戳折叠掉
  （每流独立洞表；洞内散包钳洞起点；dts 单调保护；EOF flush 包跳过）。真机 18.4GB：扫描 10.7s+
  代理 30.5s，包数逐一致（870537+680104），时长 14553.9→14509.0s，复扫无洞，跨洞 30s 解码 1.1s。
  绑定：playback_source 驱动整链（remux→扫描→代理）；代理就绪即换绑（[StudioPlaybackSource]）；
  代理绑定时 AVSyncMap 折叠为恒等+手动校正；缩略图同步换代理。[PlaybackPerf] 每 10s 报
  seek_requests_10s/丢帧统计（防 seek 反馈环回归；切换才 seek 的机制保持）。
- **P1 滚轮**：根因=QListWidget ScrollPerPixel 把 singleStep 派生成**整卡高度**（320px），
  一格=3×320=**960px**（跳 2~3 卡）。SmoothCardList 接管 wheelEvent：notch→110px，触控板 pixelDelta 直通。
- **P1 分析质量**：prompt 重写（event_summary=事件概括禁字幕复述；clip_reason=编辑判断禁数据罗列；
  hook 6-20 字；context_required low/medium/high；敢给保留意见）；schema 加四字段+长度约束；
  解析映射+旧字段回退；卡片重设（hook→为什么值得剪(accent section)→发生了什么(轻 section)→
  单行观众反应→2×2 动作；原始弹幕降入详情；卡片高 221~235px）；agy 评审两处修复
  （section 同级混淆→差异化；460px 下按钮 4 列挤压→阈值 520）。

## 验证

- 新测试：test_preset_subtitle_survival 7 项（100cue×多预设×undo×保存重开×渲染层两不变量）；
  test_p0_playback_and_assistant 5 项（proxy 包一致/链路自驱动/map 折叠/滚轮 110px/五字段解析）。
- 相关回归：样式/字幕 56 + 剪辑助手邻接 85 + FLV 套件 37 全绿。
- 真机：用户缓存已生成 continuous.mkv（18.39GB）+ 含每流洞表的 sync-map.json，下次启动自动绑定。

## 限制

- 卡片离屏渲染无产品字体/主题（裸环境 tofu），真屏视觉待用户；分析文案质量需真实 LLM 运行验证。
- 代理构建期间（真机 ~30s）播放仍走 optimized+洞映射（边界跳转）；构建完成即换绑。


---

# 追加轮 2026-09-18 II · P0 8x 播放回归

## 根因（真机日志取证）

- **Bug A（UI 1x/画面 ~8x）**：用户会话 10:59–11:00 的 MEDIA_CLOCK_POSITION
  采样显示实际推进速率 **1.76→2.00→3.26→5.48→34.8→163x 失控正反馈**，PLAYBACK_HEALTH
  的 clock.playback_rate 在 1.0↔2.0 之间震荡。机制：**mpv 控制器跨识别 reload 存活**，
  loadfile 换绑不重置 speed——识别前观看用的 2x 残留，重载后传输层/UI 归 1x；
  音频引擎以 1x 供 PCM、mpv 视频 2x → A/V/字幕三失同步；传输追随器每 tick 纠偏
  seek，形成"观测→纠正→更超前→更大纠正"风暴（用户感知的 8x 快进）。
- **Bug B（多次 seek 后回 00:00）**：§10 预言的路径实锤——Python `max(0.0, nan)`
  返回 **0.0**，NaN/非法映射目标在钳位层静默变成 seek(0)；配合风暴中的漂移
  纠正 seek 即表现为"突然回零且仍 8x"。代理文件本身无辜：头/尾 PTS、包数
  （870537+680104）、时长（14553.9→14509.0）全部验证正确。

## 修复

1. **速度迁移**：`switch_media_at_async`/`load()` 换绑后显式把控制器 speed
   压回 `self._playback_rate`（传输层真值），旧残留速率不再跨换绑存活。
2. **[PlaybackClockDebug]**：PlaybackPerf 10s 窗口读 mpv 实际 `speed` 属性，
   与 UI/传输速率差 >0.06 立即点名（ui_speed/mpv_speed/source/time_domain/map_active）。
3. **时间域属性化（§6/§7）**：canvas `_playback_time_domain`（source|content），
   在 `_preview_media_path` 绑定与 `_maybe_apply_av_sync_map` 双点设置；
   proxy=content 恒等、绝不二次过洞映射（防 §5 双映射）。
4. **[SeekTrace] + 禁静默回零（§11/§12）**：每次程序 seek 记录
   reason/project_target/mapped/source/time_domain/duration/clamped/blocked；
   输入 NaN/None（先于钳位检查，max(0,nan)=0 陷阱）或非零目标映射为负时
   **阻断+暂停+记录**，绝不 seek(0)；超时长钳到 duration 而非 0。
5. **代理采用门（§18/§19/§20）**：构建后立即 ffprobe 时长验证
   （容差 2s；8x 塌缩=0.125 比例直接拒）+ `continuous.json` v2 标记
   （generator_version/expected_duration_ms）；旧无标记产物在 adoption 时一次性
   验证（用户真机 14508999ms 验证通过并补标记），失败即删并回退 optimized+AVSyncMap。

## 验证

- `tests/test_p0_8x_regression.py` 5 项：time_base rescale（源时长-洞精确折叠+
  帧级 PTS 抽样）/ 8x 时长塌缩拒用 / 内容域双映射旁路+源域恢复 / NaN·负映射
  永不回零+超界钳 duration / 换绑把 stale speed 2x 压回 1x。
- 真机 18.4GB 驱动（real_playback_driver）：代理绑定后 1x 播放 20s 采样速率、
  mpv speed 恒 1、100 次随机 seek（含洞簇 5880–5925 与边界）无静默回零。
