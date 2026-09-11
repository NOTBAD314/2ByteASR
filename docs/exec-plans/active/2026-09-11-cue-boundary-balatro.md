# Cue 边界热路径与 Balatro 创意所有权

## Goal
定位用户每条字幕开头约 200ms 停顿的真实调用链，拆分 activeCueId 与 selectedCueId；纠正主题传递与固定模板主导架构，交付恰好三个不同构图的 Balatro 短动画供用户选择。

## Non-goals
不完整 ASR、不长播放、不改用户工程/配置/结果 schema、不做 Provider 排行榜、不自动应用候选。不修改既存 dist-prev 未跟踪目录。

## Acceptance criteria
- cue 边界全阶段实测；8 秒内至少 30 起点，静音，列表/工具开关×单/双轨；边界 P95 <16.7ms、max ≤50ms，无周期 200ms；人工选择保持且仍能编辑。
- 播放只改变被动 active 状态；时间索引、预解析缓存、局部 paint、增量轨道与预备节点；不 selection/scroll/inspector/autosave/seek/整轨重建。
- 原始 prompt/参考 hash→艺术契约→design→构图→源码→像素账本；丢失 Balatro 语义停止、不回退旧稿；旧三稿用户 3/10 且不进正例。
- 创意阶段不以技术限制重设计；自由 DOM/HTML/GSAP 经安全适配；三个 Balatro 方向保留用户 ColorRole/Material/Motion 要求。
- 每稿实际背景全图/1:1/入场保持退场三帧→内部门→2–3 秒动画；最多一次集中修订，主题服从≥8内部评价，不冒充真人认可。
- 保存源码、哈希、原始响应与图片实际传递记录；源码/Studio/生产导出/冻结门分别报告；最多一次正式构建。

## Current state
起始 2026-09-11 03:15 UTC（11:15 CST），P0 截止04:30 UTC，总截止06:30 UTC；P1开始后最多120分钟。入口 HEAD 1f1410c，前功能0c71324/2542b74。Get-Process未发现运行中的2ByteASR；现有caption-runtime包待独立核实，不能称其为用户正在运行进程。

## Tasks
1. 身份核对、隔离短cue工程、记录基线调用链。
2. active/selected所有权、缓存/局部paint修复与短矩阵、提交。
3. prompt账本/创意渲染器/负例修复，三个Balatro独立构图。
4. 三帧审查、一次集中修订、短动画/Studio/导出；通过源码门后一次独立构建与身份验证。

## Verification strategy
正常入口、tmp隔离项目/设置/缓存、每次自动播放≤8秒且音量0。计时记录于内存，结束再落盘，区分调用耗时、GUI heartbeat与可见视频frame delta。Qt回归分文件offscreen，UI截图验证原生窗口/视频。旧包不覆盖。

## Findings
- 现源码 _follow_playhead_selection 仍调用 select_cue(hydrate=False)，会写正式scope、timeline选择、selectRow和PositionAtCenter滚动；不是被动高亮。200ms具体阻塞尚待实测。
- timeline选择 invalidate_ranges会使静态整图失效；播放光标已使用QWidget局部update。
- 用户补充 EXE 路径与旧包一致；隔离进程自检确认0c71324/SourceSHA a06fb479b4098d21c60a71c10e442f8196fc18d3ef9a3cc7e2c0eb0a62a868e0，8门/0请求。用户工程路径未提供。
- 原生单/双轨原调用链：每次起点31次正式选择/滚动/整幅timeline；短fixture未复现200ms。真实旧验证工程generation_metadata加到短fixture时，旧follow模块重放P95 17.20ms，其中重复冻结metadata12.72ms；该重放不是原EXE计时。
- Web初次修后P95仍31.89ms。29次备用位图最终被LIVE_SKIPPED_WEB_LIVE丢弃；禁止温热Web重复备用渲染后P95 13.37ms/max21.59ms。
- 浏览器生命周期探针又确认每条225ms字幕的时钟越界竞态：仅32个起点却创建多个worker/page_load（126–151ms），使字幕接近末尾才出现；修为显式stop拥有线程退出，暂时无active cue只等待。

## Decisions
用户本轮要求覆盖旧plan中静态稿/本地默认回退/house style规则。实现只围绕两项任务。

## Progress
- 03:23 UTC 完成要求、当前代码与近期契约检查，准备隔离基线探针。无产品行为修改、无Provider请求、无构建。
- 03:58 UTC active/selected拆分、局部paint、immutable revision共享、后台当前+2缓存已实现。8组原生矩阵全通过（32起点/7.65s/选择保持/手动点击）；Web节点与页面生命周期复验中。实际WGC帧号在30个边界P95/max16.667ms，普通帧max33.333ms，未见周期200ms；不将GUI回调frame delta冒充可见视频帧。所有失败/中间结果保留tmp/cue-boundary。
- 定向测试：ownership6、caption7、round22六、round23三、round27十一、手动选择一通过。round14两失败一teardown错误待隔离旧基线与异步预备差异；不宣称全回归通过。
- 04:08 UTC P0实现阶段收口（53分钟，未耗尽75分钟）。最终8项ownership、caption7、round22六、round23三、round27十一、手动选择一、异步预备一通过；旧round14按钮失败+teardown在HEAD重放一致，保留不扩大修复。最终Web双轨+旧元数据32起点P95 6.9766/max7.1677ms，单页面31/31预建节点命中；0GUI PNG解码。WGC30边界/381普通更新均P95/max16.667ms，未见周期200ms。非边界GUI心跳最大59.50ms，Web抓帧传输约62ms、225ms极短cue首帧仍会晚于起点，不等同视频冻结，未掩盖。
- P1从04:08 UTC开始，最多至06:08 UTC；总截止06:30 UTC不变。P0旧用户工程复现/冻结回归仍待后续门，尚未构建。
- 05:02 UTC P1机制源码门：所有新请求转自由HTML/CSS/MotionSpec，ledger绑定raw/ref/source/pixel哈希；旧三稿3/10负例、认可历史参考另存。26项机制/动作/旧恢复测试通过，真实面板两项通过。唯一美术集中修订已完成；另修长句最窄祖先测量和C共面描边3D合成技术缺陷。三稿共享GSAP/Remotion六帧、短cue/长句/逆序可见误差/hard-end均通过；真实3秒ProRes解码六帧MAE均<0.50。没有以静态浏览器替代视频验收。
- HyperFrames实际CLI lint/runtime/motion通过（3秒、61动作采样），通用layout检查把多层描边/透明梯度字芯判作遮挡或未绘制，原始错误保留，未宣称整套check绿灯。Studio原生截图探针首次参数转义错误；修正后重新运行中。Agy外发图片被自动审批拒绝，未执行；Astra直接读图审核，主题评分8.2/8.8/8.2，非用户评分。图像端点一次404，无伪造插画。

## Blockers
PySide6运行权限已批准，使用现有.venv-main；没有重建环境。用户原工程路径和theme(2).html未定位；Agy外发审核被自动审批拒绝，采用助手直接看图。新候选尚未用户选择；尚未正式构建，P1截止06:08 UTC。
