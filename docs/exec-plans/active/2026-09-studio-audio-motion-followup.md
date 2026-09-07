# Studio 音频、双轨流畅度与操作修订

## Goal
落实 2026-09-07 最新真人反馈：暖纸色整卡入口、清楚对齐的视频控件、统一音频输出、平滑双轨和快速 FLV 跳转、最终字幕直接识别、拖入新视频可新建 V3/V4。

## Non-goals
不改用户工程/配置/输出，不更改持久化数据契约，不以平均解码帧率代替播放体验验收。

## Acceptance criteria
- 首页工作台有暖牛皮纸色层次，整卡可鼠标/键盘进入。
- 视频输入与下拉框在 warm/plum 主题都清楚可辨，旋转与 X 数值左沿对齐。
- Studio 识别不再显示快速分析用途，直接执行最终字幕。
- 拖入视频可选现有轨道或新建轨道，V3/V4 可播放/撤销。
- 主轨和叠加轨使用同一应用音频输出；seek 清除旧音频，时钟保持单一真相源。
- 测量双轨实际帧间隔、时间轴更新、快速连续 seek 与 FLV 准备/缓存行为；改进有前后证据。
- 相关回归、headed warm/plum、本地视觉复核、冻结包进程内验收完成后交付。

## Current state
入口 HEAD 3f5f10a；6 个既有修改原样备份 tmp/studio-audio-motion/entry.patch。此前测试使用不同素材且平均约60fps仍被真人反馈推翻；本轮重新核验长 FLV 和双轨。

## Tasks
- [x] 定位播放时钟、音频/视频解码与 seek 热路径；补充连续帧/快速 seek 探针。
- [x] 暖纸色整卡、面板对比度/对齐、直接最终字幕与新轨拖入（源代码与功能回归；最终多主题/冻结验收仍待）。
- [x] 统一音频输出并处理 seek 代际、预加载与播放更新阻塞（解码线程迁移见 Findings）。
- [ ] 回归、headed/视觉迭代、冻结验收、分块提交。
- [ ] 更新事实源/架构/必要 ADR，完成后归档。

## Verification strategy
测试使用 tmp 下隔离配置与复制 fixture；不修改真实用户项目。功能断言与高分位/最大帧间隔、恢复耗时结合。用户 2026-09-07 稍后明确重新启用 agy，视觉辅助与审美评判走 agy（gemini-3.8-flash-high 无头读图），交互/几何正确性仍用程序化检查互补。

## Findings
- 当前主轨通过 mpv 出声，叠加轨通过各自 Qt sink，符合用户看到两个 Windows 音量应用的现象。
- 复制用户同名长 FLV 与 60fps MP4 到 tmp，建立隔离工程，在 V2 约88.5%缩放、1.25°旋转且选中的场景复现。旧播放模块基线 `tmp/studio-audio-motion/20260907-152622`：时间轴间隔 p95 93.83ms、最大231.96ms，尽管平均57.47fps，证实平均fps不足以验收。
- 第一轮优化 `20260907-153056`：时间轴 p95 46.55ms、最大127.03ms（含暂停收尾样本），59.19fps。静态手柄缓存、减少重复合成/原生位图传输有效，仍继续处理主线程 QVideoFrame.toImage。该轮导出画幅及不可拖动断言通过。
- 解码线程轮 `20260907-161534`：toImage 移出 GUI 后合成 fps 55.3、render_p95 6.65ms；seek 期间 V2 恒可见、约 400ms 收敛（"V2 消失一阵"修复）；但音频 seek 后漂移 -30~-50ms 稳态、连跳 -137→-178ms 渐增。
- 异步发布+漂移补偿轮 `20260907-163913`：`_estimated_source_ms` 扣除 sink 未渲染缓冲后，简单 seek 漂移 -2~-31ms、连跳 ±10~33ms（不再渐增）；视频 overlay 写盘+投递下沉专用线程（GUI 侧 publish p95 5.64→0.22ms，按 caller="video_compositor" 门控，字幕/特效与测试宿主保持同步）；心跳 p95 29.18ms、playhead p95 39.6ms（目标仍差，残余在合成栅格 render_p95 5.05ms 与每帧 trace/deepcopy）。
- **退出楔死根因（两轮复现）**：`QThread.wait` 实证释放 GIL（57ms 干净返回）；真死锁是 ABBA——worker 在 shutdown 的 `disconnect` 持 GIL 等 WMF 发射锁，WMF 发射线程持发射锁等 GIL，GIL 永久楔死（表现为 close 清理 `Thread.start()` 永不 bootstrap、~121 原生线程排队抢 GIL）。修复=release 先 `_suspend_call`+50ms 排空窗再 shutdown，worker shutdown 先 `player.pause()` 再断连；绝不 `terminate()`（被杀线程持 GIL 同样楔死）。
- FLV 后台无损索引缓存已生成并通过时长/音视频相对起点检查；测量脚本支持从上一轮预置缓存（测稳态）；缓存命中后 seek ~400ms 收敛。冷缓存首次仍需后台 remux（1.4GB 级分钟级），属已知代价。
- 既有脏基线（HEAD 即失败，非本轮引入）：p9a_r4 两项、r5 lifecycle、p9b publish_gap、p68 五项（transform_drag/analysis_purpose/ai_preview×2/ai_recipe）。

## Decisions
- 保留既有未提交修改，新增代码按可验证里程碑提交。
- 用户 2026-09-07 晚间指示：**重新启用 agy** 做视觉辅助与审美评判（覆盖同日早间"停用"指示）；skill 已按此重写，含本机调用通路。
- `_DecoderWorker` 迁入专用 QThread（studio-secondary-decode，HighPriority）：`QVideoFrame.toImage()` 回读移出 GUI 线程；停机链 shutdown_complete→thread.quit（DirectConnection）保证排队 shutdown 先于事件循环退出；`test_secondary_release_*` 两测试随新契约改写（旧测试名"without_a_custom_qthread"记录的是已被本轮推翻的旧决策）。
- `test_primary_mpv_startup_owns_audio_decode` 上一会话改成自相矛盾（新旧行为各留一行断言）；修正为 `test_primary_mpv_startup_never_opens_audio_device` 并补 display-resample 断言。

## Blockers
（无——解码线程生命周期测试已通过；真实媒体 headed 复测进行中。）

## Progress
- 2026-09-07：建立计划并备份入口差异，开始审计。
- 2026-09-07：暖纸整卡、控件对齐与对比、最终字幕、新轨道选择已实施；plum 本地截图已检查。新增统一 PCM 混音与 FLV 索引缓存，进入真实媒体回归。
- 2026-09-07：按用户新指示重写 `.agents/skills/agy-visual-review/SKILL.md`，保留旧名兼容入口，明确今后默认不调用 agy/外部评审，由当前助手做本地验收。
- 2026-09-07（晚）：agy 四图分析完成（确认混音器双条目 2ByteASR=14/MPV=55、输入框对比度 1.3-1.5:1、旋转框左偏 24-32px、牛皮纸色相 34-38° 方向）；解码线程迁移落地，生命周期 31 测 + 全相关回归 99/99 通过；headed 测量脚本支持预置 FLV 索引缓存（测稳态）。

