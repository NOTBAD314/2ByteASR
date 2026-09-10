# 已确认双主播、可见吸附与内嵌快捷键；V3 静态选择门

## Goal
用户已确认原始 MOSS S03 是第二位主播；S02/S03 都必须应用为当前工程字幕轨。阶段 A 验证全部通过才进入阶段 B 三份静态英雄帧，等待真人选择。

## Non-goals
不再推断身份，不完整 ASR、不发送 Stage9 请求、不扩展视频性能、不长播放；原缓存只读，验证工程和证据写 tmp/confirmed-speakers。阶段 A 至多一次独立 onedir，B 不构建、不写动画、不完整视频渲染。

## Acceptance criteria
- [ ] 真实下拉/应用事件，仅选择 S02/S03、其余待确认时当前工程立即双轨/双说话人 cue；成功/未应用状态明确，失败原子回滚；保存重开/Undo/Redo稳定。
- [ ] 自动持续跨度常量80%→60%，命名日志清楚；人工标签绕过所有自动门；原始标签不改，显示/导出按说话量编号、实名保留。
- [ ] 管理表斑马纹/hover/修改态分离，代表片段按原始边界/时间码独立显示；应用摘要显示轨数、cue数及未确认候选。
- [ ] 默认只吸附真实字幕/素材边界、播放头、标记/视频切点；像素门、hysteresis、Alt与真实鼠标跨缩放验证。
- [ ] 快捷键在现有工具区内编辑/重置/冲突/保存/取消；V1/V1+V2 暂停/播放实屏非黑、实例/parent/媒体/窗口/进程不变。
- [ ] L→暂停→普通1×、手动倍率分离、边缘10px/resize优先、Stage9 HTTP Snapshot零请求回归。
- [ ] A全部通过后至多一次独立包，Build Truth/包内自检/短测、SHA256、文档和提交。
- [ ] B读取字幕设计规范，V3 DesignSpec实际消费视觉字段；同一句/背景/安全区三份1920×1080静态英雄帧与1:1裁切/无A-B-C标签对照，多背景逐项检查。禁止自动选择与动画。

## Current state
开始 2026-09-10 19:05 CST / 11:05 UTC。A硬截止20:20 CST /12:20 UTC；B启动后60分钟，最迟21:20 CST /13:20 UTC停止。入口HEAD 90ae0de；唯一既有未跟踪 dist-prev-8f242df-prebuild/ 保留。旧计划身份待确认结论已由本轮用户确认取代。

## Tasks
1. 修复应用阻断、事务与独立显示映射，管理页改善，真实窗口验证。
2. 收紧吸附，快捷键改工具区子页面；定向鼠标和实屏短矩阵。
3. 阶段A相关回归/提交/独立一次包与验证。
4. 满足A后V3视觉契约/资产与三份静态稿，停在真人选择门。

## Verification strategy
Qt按文件独立运行；QTest真实QWindow鼠标/键盘，实屏抓取保留mpv原生视频；播放静音每段≤10秒。副本明确作为已应用工程在同一可见Studio内验证，不能用隐藏候选工程冒充。原文件哈希守卫、外网封禁；证据在tmp。

## Findings
应用直接断点在speaker_recovery.rebuild_selected_speakers：unresolved持续标签S06触发ValueError，cue创建之前退出。旧验证把其它标签全部设game，未覆盖用户保留待确认的真实路径。截图2顶部正文恰是该异常文本。
80%准确常量为moss_firered_pipeline.MOSS_HOST_MIN_SPAN_RATIO，消费者select_host_speakers；与声纹阈值无关。默认吸附在studio_timeline._snap_time末尾从波形最低幅值构造“静音位置”，另需核验semantic来源。
快捷键仍走SpringDialog/DialogSurface原生弹窗，需要替换为现有工具区内的QWidget。

## Decisions
人工主要说话人选择优先于未决候选/人数/自动置信门。未决候选保留为独立提示，不阻断已确认轨道。raw IDs不改，显示映射使用既有可扩展metadata及speaker.name，保存Undo同步事务。

## Progress
- 19:14 完成入口追踪，开始第一里程碑实现。
- 19:22 真实主工具栏→管理弹窗→S02/S03两下拉真实QWindow鼠标→应用通过，S06保持unconfirmed。32项窗口门通过；同一个project对象立即1轨32cue→2轨49cue（raw S02=32/S03=17），显示S01/S02；实际保存按钮、切换工程后真实磁盘重开、Undo/Redo和SRT分轨通过。源工程与全部缓存SHA不变。证据tmp/confirmed-speakers/headed-r3；r1混合鼠标投递失败、r2异步重开断言过早均保留，不算通过。
- 恢复/候选定向20项通过（包括故障刷新回滚、稀疏0.2秒人工标签、未确认S06、实名保留）。新快捷键QWidget与可见吸附实现待下一里程碑验收。

## Blockers
暂无；阶段B严格依赖A的全部验收。
