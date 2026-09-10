# 已确认双主播、可见吸附与内嵌快捷键；V3 静态选择门

后续用户已取消本文件的透明熊前置硬门；四回归与三份无角色静态稿已在[后续完成计划](../completed/2026-09-10-studio-four-regressions-static-v3.md)交付。下文保留前轮历史状态，不再作为当前资产阻塞或构建身份依据。

## Goal
用户已确认原始 MOSS S03 是第二位主播；S02/S03 都必须应用为当前工程字幕轨。阶段 A 验证全部通过才进入阶段 B 三份静态英雄帧，等待真人选择。

## Non-goals
不再推断身份，不完整 ASR、不发送 Stage9 请求、不扩展视频性能、不长播放；原缓存只读，验证工程和证据写 tmp/confirmed-speakers。阶段 A 至多一次独立 onedir，B 不构建、不写动画、不完整视频渲染。

## Acceptance criteria
- [x] 真实下拉/应用事件，仅选择 S02/S03、其余待确认时当前工程立即双轨/双说话人 cue；成功/未应用状态明确，失败原子回滚；保存重开/Undo/Redo稳定。
- [x] 自动持续跨度常量80%→60%，命名日志清楚；人工标签绕过所有自动门；原始标签不改，显示/导出按说话量编号、实名保留。
- [x] 管理表斑马纹/hover/修改态分离，代表片段按原始边界/时间码独立显示；应用摘要显示轨数、cue数及未确认候选。
- [x] 默认只吸附真实字幕/素材边界、播放头、标记/视频切点；像素门、hysteresis、Alt与真实鼠标跨缩放验证。
- [x] 快捷键在现有工具区内编辑/重置/冲突/保存/取消；V1/V1+V2 暂停/播放实屏非黑、实例/parent/媒体/窗口/进程不变。
- [x] L→暂停→普通1×、手动倍率分离、边缘10px/resize优先、Stage9 HTTP Snapshot零请求回归。
- [x] A全部通过后至多一次独立包，Build Truth/包内自检/短测、SHA256、文档和提交。
- [ ] B读取字幕设计规范，V3 DesignSpec实际消费视觉字段；同一句/背景/安全区三份1920×1080静态英雄帧与1:1裁切/无A-B-C标签对照，多背景逐项检查。禁止自动选择与动画。

## Current state
开始 2026-09-10 19:05 CST / 11:05 UTC。A硬截止20:20 CST /12:20 UTC；B启动后60分钟，最迟21:20 CST /13:20 UTC停止。入口HEAD 90ae0de；唯一既有未跟踪 dist-prev-8f242df-prebuild/ 保留。旧计划身份待确认结论已由本轮用户确认取代。

最终状态：A于19:39完成；B于20:02因合格透明吉祥物资产缺失停在资产门。内置image_gen唯一一次请求返回HTTP404，没有输出图片；没有Grok调用、没有动画/视频渲染、没有第二次构建。V3契约与三份明确标记“未生成英雄帧”的设计计划已保存，实际三份资产前置门均阻断，rendered_options=0、checked=0、selected_concept_id为空。不能声明STATIC OPTIONS READY。本计划保留active等待资产服务恢复或合格资产输入。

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
- 19:34 第二里程碑：恢复/候选最终21项、Stage9离线/回环47项、旧管理/声学/倍率9项、旧切分合并20项、主题尺寸7项均通过。100%实际DPR鼠标77项，150%新增1秒极限zoom/S01与S02双向边缘后79项。源码正常入口183项通过，真实V1/V1+V2四场的打开前/打开后/关闭后12张Studio原生屏幕图均非黑；已亲看快捷键功能、双视频及管理斑马纹/双轨/空白无吸附图。
- 首次workflow-r1虽171逻辑断言通过，但截图拍到前台Premiere，像素门作废。增加HWND归属硬断言与仅测试窗口原生置顶，不重建句柄后，workflow-owned-r2的183项才作为有效像素证据。未用重复重跑覆盖产品失败；此项属于验收捕获修正。
- S03第一里程碑commit 816a91f；源码阶段A门已满足，准备第二提交及唯一独立onedir。尚未进入B。
- 19:39 阶段A完成（约34分钟）。第二提交a037af4；唯一构建89.839秒，12,158,938字节。Build Truth505输入/493原文件/258归档模块差异0；源码与包内正常入口各183项通过，包内Stage9真实Provider/CLI/cache replay均0。旧Stage9包SHA未变。B自19:39 CST /11:39 UTC起算，硬截止20:39 CST /12:39 UTC。
- 20:02 B停止于资产硬门（约23分钟，未达到60分钟上限）。读取了用户指定字幕/HyperFrames/GSAP/Remotion规范；按HTML标题和实图认定正面Balatro CRT Mult、负面雪坡探看，不按A/B编号猜。唯一内置imagegen调用立即404；仓库无合格透明熊，近期生成目录实际为兔耳角色精灵，无替代资格。没有重试或换API/模型，没有生成占位稿。
- V3新增15项视觉字段的结构校验、实际静态HTML层/颜色/字体/局部底板消费、可信本地PNG/WebP身份/Alpha/尺寸资产门、逐项视觉证据门；`prepare_static_v3_options`先核验全三稿资产再返回静态预览文档，不调用Provider、不自动选择、不创建MotionSpec。默认既有V2生成/运行时保持兼容；V3是显式静态编译入口，尚未作为Studio默认候选发布。
- 三份设计计划（冰原承台/雪脊切面/霜雪徽冠）与schema在`examples/web-themes/polar-static-v3/`，全部motif_asset=null/asset_source=pending。V3新17项+旧英雄帧/动作15项=32定向测试通过，仅证明技术契约。实际资产门结果`tmp/confirmed-speakers/v3-asset-gate.json`的三项均BLOCKED_MOTIF_ASSET。请求prompt及404在`v3-imagegen-request.md`。全画面、1:1裁切、contact sheet、多背景视觉验证仍未完成，checked=0是失败而非放行。

## 阶段A交付证据
- 包：`dist/confirmed-speakers-20260910/2ByteASR/2ByteASR.exe`（运行a037af4）。SHA256=`23f1f78fd84164f7d66dd42cd790637da3f032ce57d84f43a68fc842d088c21a`；SourceSHA256=`54321dfe025df5392b063357593deb0efede7f3dc754ee172d19ff090633d370`。git_dirty仅来自既有dist-prev未跟踪目录，已验证源码指纹/原文件/编译模块一致。
- 说话人前图：用户本轮附件1/2；当前修复后应用前/未应用/应用后：`tmp/confirmed-speakers/headed-r3/{before-manager,pending-manager,applied-manager}.png`。同一可见当前工程双轨：`dual-tracks-current-studio.png`；32项完整记录`result.json`。
- 独立可查看的已应用工程：`tmp/confirmed-speakers/headed-r3/confirmed-current-project.2byteproj`，1轨32→2轨49（原始S02=32、S03=17），S02→显示S01、S03→显示S02。它是本轮实际按钮应用/保存/重开的显式验证副本，原用户工程/缓存只读不改；修复面向任意当前打开工程的同一应用链，未创建隐藏候选冒充。
- 空白不吸附/字幕真边/视频边：`tmp/confirmed-speakers/snap-100/{blank-no-snap-8000,real-cue-edge-8000,real-video-edge-8000}.png`；150%与高zoom复验在`snap-150`。
- 快捷键实屏：`tmp/confirmed-speakers/workflow-frozen/V1-shortcut-paused-open.png`与`V2-shortcut-playing-open.png`，同目录含四场×前/开/关12图和183项JSON；源码有效证据在`workflow-owned-r2`。`workflow-r1`像素门作废，不能引用其Premiere截图。
- Stage9离线47项、管理/时序/倍率9项、恢复/候选21项、切分合并20项、主题尺寸7项、已有导出2项通过；不将重复集合累加。100%77与150%79真实鼠标门；源码/包正常入口各183。构建/Build Truth在`tmp/confirmed-speakers/build`，包内自检在`frozen-stage9`。

## Blockers
阶段B缺合格的可辨北极熊+滑雪镜透明PNG/WebP；内置imagegen返回404。遵守用户“没有合格资产就报告阻塞”的硬要求，不生成/交付失败候选，不声称三稿已就绪。取得资产后需接本地静态浏览器验收并补齐三背景/实际尺寸/裁切/contact sheet，等待用户选择；不自动进入动画。

## 阶段A截图

用户反馈原图（应用前仍只有S02）：

![用户反馈说话人管理](../../../tmp/confirmed-speakers/user-before-speaker-manager.png)

当前应用成功、代表片段/斑马纹/候选提示：

![应用成功后的管理页](../../../tmp/confirmed-speakers/headed-r3/applied-manager.png)

同一个当前工程的两条真实字幕轨和双说话人列表：

![双轨当前工程](../../../tmp/confirmed-speakers/headed-r3/dual-tracks-current-studio.png)

空白位置不显示吸附反馈；靠近真实S02字幕边缘才显示目标：

![空白位置无吸附](../../../tmp/confirmed-speakers/snap-100/blank-no-snap-8000.png)

![真实字幕边缘吸附](../../../tmp/confirmed-speakers/snap-100/real-cue-edge-8000.png)

唯一新包中的内嵌快捷键页面，V1/V2播放画面均正常：

![新包快捷键与双视频](../../../tmp/confirmed-speakers/workflow-frozen/V2-shortcut-playing-open.png)
