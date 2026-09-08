# 2026-09-08 主题响应、画布适配、轨道增益与播放首尾

## Goal
落实用户对 pipeline EXE 的人工测试反馈：减少约六秒主题切换冻结、主页工作台随主题着色、新增深葡萄紫/酒红/粉白主题、修复三种画布适配、支持逐轨分贝音量与 G 快捷键、改善多轨起播/倍速/片尾音频连续性。

## Non-goals
不修改真实用户工程、reports 或用户配置；保留现有主题；不变更识别契约。不扩展成完整 DAW，不以平均发布 fps 代替声音与长帧验证。

## Acceptance criteria
- [ ] 主题切换有前后耗时证据，无数秒 GUI 阻塞；工作台卡在五主题下使用各自配色。
- [ ] 新增独立“深葡萄紫”主题，酒红主动作、粉白辅助，正文/选择态清晰。
- [ ] contain/cover/stretch 在不同宽高比的主轨/叠加轨立即改变画面，撤销、保存重开、导出语义一致。
- [ ] 可选择每条媒体音轨，G 打开 dB 增益调节；输入文字时不抢 G；撤销/保存重开/实际混音有效。
- [ ] 多轨冷起播、暂停恢复、seek、1×/2×及片尾有音频连续性与 GUI 长帧证据；不再以丢弃首段 PCM 掩盖启动延迟。
- [ ] 定向测试、headed 自身视觉、冻结包进程内验收，分块提交并交付新 EXE。

## Current state
入口 HEAD 1c68d33；工作树只有未跟踪 dist-prev-8f242df-prebuild/。用户在 pipeline EXE 人工反馈明确覆盖先前平均帧率验收结论。既有主音频为单 ffmpeg 混音 + Qt sink；启动存在 trim_startup_pcm 丢帧策略。主页 surface_qss 使用固定深棕纸色。适配字段已存储并接信号，待追踪消费链。

## Tasks
- [ ] 采集主题/播放基线，审计适配、音频所有权/时钟及逐轨参数。
- [ ] 主题响应与新增配色里程碑。
- [ ] 适配与轨道 G 增益里程碑。
- [ ] 播放预缓冲、倍速、片尾连续性里程碑。
- [ ] headed/frozen 验证、事实源/架构更新、归档。

## Verification strategy
全部 fixture/config 放 tmp/theme-track-playback。Qt 回归按文件隔离；真实窗口截图自身读图（用户已停用 agy）。生成有明确首尾声音的异宽高比三轨素材，测时钟/PCM/重启/underrun/GUI 帧间隔，冻结包独立 dist 目录避免影响用户运行实例。记录自动验收与真人听感的区别。

## Findings
- 主题全局 setPalette/setStyleSheet、Studio 局部 QSS 和 allWidgets 刷新可能造成重复 polish，需测量后收口。
- build_surface_qss 为所有暗色主题指定同一棕色；现有主页未真正跟随主题。
- 主题基线真实窗口 3642 widgets：5.6–5.8s（含 cProfile）；QStyleSheetStyle.objectName 为空导致每次重建 Fusion（约1.5s），QApplication QSS 重复遍历约31万样式事件（约3.5s）。改为窗口所有权+隐藏组件首显刷新后 1.56–1.78s。
- 音频基线三轨6秒1×出现24个source generation、2×出现约20个；ffmpeg正常退出早于PCM消费完成，被误判死亡反复重启。进程returncode=0与管道EOF均保留缓冲；自然片尾排空而非reset。
- 起播改为可取消的预缓冲门，PlaybackClock仍为唯一权威；音频不再追赶时钟而丢首段PCM。变速保留用户选择，先预缓冲后继续。
- 适配原来保留82.75%缩放，所以同宽高比填满无效果；作为明确画布预设重置几何。V1变换此前仅编辑框消费，现与导出共用合成几何。

## Decisions
- 深葡萄紫新增独立 key，旧 plum 暖夜炭主题保留。
- 逐轨增益优先利用现有工程扩展状态，保持旧文件兼容；不覆写用户数据。

## Blockers
无。

## Progress
- 2026-09-08：阅读当前状态/活计划导航/Studio 播放 ADR 与验证约定，建立本轮验收计划。
- 2026-09-08：主题/逐轨增益/适配源码落地；五主题主页自身视觉检查；theme_manager、secondary_theme、timeline_theme全绿。新8项测试覆盖真实PCM首尾/倍速/增益导出与存储。旧audio_motion一项仍patch已退役Qt后端，记录为fixture失同步，待更新。
