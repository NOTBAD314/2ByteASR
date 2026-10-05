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
测试使用 tmp 下隔离配置与复制 fixture；不修改真实用户项目。功能断言与高分位/最大帧间隔、恢复耗时结合。依据用户 2026-10-05 删除 agy 审美 skill 的要求，后续视觉辅助与审美判断由当前助手直接检查本地整页截图与真实动画，交互/几何正确性仍用程序化检查互补。下方 2026-09-07 的决定与已完成评审仅保留历史事实。

## Findings
- 当前主轨通过 mpv 出声，叠加轨通过各自 Qt sink，符合用户看到两个 Windows 音量应用的现象。
- 复制用户同名长 FLV 与 60fps MP4 到 tmp，建立隔离工程，在 V2 约88.5%缩放、1.25°旋转且选中的场景复现。旧播放模块基线 `tmp/studio-audio-motion/20260907-152622`：时间轴间隔 p95 93.83ms、最大231.96ms，尽管平均57.47fps，证实平均fps不足以验收。
- 第一轮优化 `20260907-153056`：时间轴 p95 46.55ms。静态手柄缓存、减少重复合成有效。
- 解码线程轮 `20260907-161534`（worker 整体上 QThread）：合成提速、seek 期间 V2 恒可见 ~400ms 收敛；但 close 楔死复现。
- 异步发布+漂移补偿轮 `20260907-163913`：`_estimated_source_ms` 扣除 sink 未渲染缓冲，seek 漂移收敛且不再渐增；视频 overlay 写盘+投递下沉专用线程（GUI 侧 publish p95 5.64→0.22ms）。
- **关停楔死完整链条（消融实验定案）**：①`QThread.wait` 实证释放 GIL（干净 57ms 返回）非元凶；②worker 关停槽 51ms 完整跑完（文件级时间戳实证）非元凶；③close 清理线程 `Thread.start()` 恒卡 = GIL 已被楔死的表现而非原因；④begin_close_page 第一步即抛错跳过全部拆解时进程干净退出 → 毒源在 WMF 拆解本身；⑤**跨线程 `frame.toImage()`（无论整个 worker 还是转换 hop）使 WMF-backed QVideoFrame/IMFSample 寿命越过会话终结，会话析构与回调编组互等 GIL** → 楔死/原生崩溃两副面孔；⑥消融 A（转换内联+异步发布保留）= 干净退出 EXIT_CODE=0。终局结构=控制面（player/sink/seek 状态机）回 GUI 线程（五十轮验证模型）+ 转换内联 + 清理线程预孵化于任何 WMF 拆解之前（事件交接）+ 绝不 terminate。
- 终局数字 `20260907-174140`：playhead p95 37.5ms（基线 82~93）、fps 59.7、underruns 0、seek 漂移 ±10~85ms 无渐增、EXIT_CODE=0。转换线程保留在 `TWOBYTEASR_INLINE_FRAME_CONVERT` 旗标后，后续做 map+memcpy(GUI)→numpy 转换(worker) 的安全管线可再拿回 ~8ms。
- FLV：IndexedMediaCache 后台无损 remux；测量脚本从上一轮预置缓存测稳态；缓存命中 seek ~400ms。冷缓存首次需后台 remux（1.4GB 分钟级），已知代价。
- 既有脏基线（HEAD 即失败，非本轮引入）：p9a_r4 两项、r5 lifecycle、p9b publish_gap、p68 五项、test_studio_ui KI 崩溃+两断言（HEAD 模式逐字符一致）。

## Decisions
- 保留既有未提交修改，新增代码按可验证里程碑提交。
- 用户 2026-09-07 晚间指示：**重新启用 agy** 做视觉辅助与审美评判（覆盖同日早间"停用"指示）；skill 已按此重写，含本机调用通路。
- `_DecoderWorker` 迁入专用 QThread（studio-secondary-decode，HighPriority）：`QVideoFrame.toImage()` 回读移出 GUI 线程；停机链 shutdown_complete→thread.quit（DirectConnection）保证排队 shutdown 先于事件循环退出；`test_secondary_release_*` 两测试随新契约改写（旧测试名"without_a_custom_qthread"记录的是已被本轮推翻的旧决策）。
- `test_primary_mpv_startup_owns_audio_decode` 上一会话改成自相矛盾（新旧行为各留一行断言）；修正为 `test_primary_mpv_startup_never_opens_audio_device` 并补 display-resample 断言。

## Blockers
（无——解码线程生命周期测试已通过；真实媒体 headed 复测进行中。）

## Progress
- 2026-09-07：建立计划并备份入口差异，开始审计。
- 2026-09-07：暖纸整卡、控件对齐与对比、最终字幕、新轨道选择已实施；新增统一 PCM 混音与 FLV 索引缓存，进入真实媒体回归。
- 2026-09-07（晚）：agy 重启用（覆盖早间停用指示）；四图分析完成；解码线程→消融定位→终局结构（控制面回 GUI+转换内联+清理线程预孵化）；契约测试修正（p9a_r6 自相矛盾、p8c 生命周期、p68 识别弹窗/缩略图门控）；逐文件回归全绿（合并进程崩溃与 test_studio_ui F 模式均与 HEAD 一致）；真实媒体 headed 终局 EXIT_CODE=0。
- 2026-09-07（晚）：分块提交 d95c9e5（UI 里程碑）+ 8636ab8（播放/音频/关停里程碑）。

## Remaining
- [x] 冻结包（EXE）进程内验收与 dist 入位（7bc24e8；frozen 打开/播放/关闭链验证，退出僵尸记 KI-20）。
- [ ] map+memcpy→numpy 安全转换管线（拿回跨线程转换收益，需 YUV 色彩正确性验证）。
- [ ] KI-20：Qt 升级回归 or 叠加层解码进程化（与音频混音同构）。
- [x] 双主题 agy 审美复核截图归档（tmp/studio-audio-motion/20260907-180014 等）。

