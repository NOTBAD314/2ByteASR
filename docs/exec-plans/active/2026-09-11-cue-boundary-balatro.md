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
起始 2026-09-11 03:15 UTC（11:15 CST）；P0实现04:08 UTC收口，53分钟。P1从04:08开始，截止06:08 UTC；总截止06:30 UTC。入口HEAD 1f1410c，旧包身份已核实为0c71324；唯一新包为22f1787，源码哈希一致。三稿已做源码生产导出与冻结Studio短播，未应用正式工程。用户原工程200ms现象仍未原样复现，计划保留active以记录未关闭项。

## Tasks
1. 身份核对、隔离短cue工程、记录基线调用链。
2. active/selected所有权、缓存/局部paint修复与短矩阵、提交。
3. prompt账本/创意渲染器/负例修复，三个Balatro独立构图。
4. 三帧审查、一次集中修订、短动画/Studio/导出；通过源码门后一次独立构建与身份验证。

## Verification strategy
正常入口、tmp隔离项目/设置/缓存、每次自动播放≤8秒且音量0。计时记录于内存，结束再落盘，区分调用耗时、GUI heartbeat与可见视频frame delta。Qt回归分文件offscreen，UI截图验证原生窗口/视频。旧包不覆盖。

## Findings
- 现源码 _follow_playhead_selection 仍调用 select_cue(hydrate=False)，会写正式scope、timeline选择、selectRow和PositionAtCenter滚动；不是被动高亮。实测旧链路存在正式选择副作用，但未把200ms归因于单一未测步骤。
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
PySide6运行权限已批准，使用现有.venv-main；没有重建环境。用户原工程路径和theme(2).html未定位；Agy外发审核被自动审批拒绝，采用助手直接看图。新候选尚未用户选择；唯一正式构建和冻结短播已完成。当前没有自动视觉服务审核闭环；继续生成会在VISUAL_REVIEW保留源码与预览，不用虚构分数开放选择。

- 05:25 UTC 唯一冻结包13项离线门通过，0网络请求；516原文件/268归档模块/528构建输入核对一致。冻结双轨Web+旧元数据32起点P95 7.2888/max7.7486ms；WGC真实30边界/381普通更新P95/max均16.667ms。手动点击可编辑，播放不改变正式选择。
- 05:27 UTC 三稿冻结Studio各3.157秒静音、原生截图和录屏通过，分别发布48/48/47帧；LIVE平均61.07/60.09/61.16ms，不声称30fps。实际窗口检查已完成，原生橙色编辑框仍按文字代理而非整套主题边界，是已知未解决项。
- 05:34 UTC 三份Remotion交付入口实际编译/第45帧通过；首次没有publicDir导致字体404的结果排除，指向现有renderer/public后MAE均<0.084。仅改examples交付入口，生产构建输入未变化，无第二次EXE构建。整理九项证据并停止增加实验。

## 最终报告（用户要求的九项）

### 1. 实测调用链与200ms结论

用户给出的旧EXE为`dist/caption-runtime-20260911/2ByteASR/2ByteASR.exe`，独立冷启进程内身份为`0c71324df57bab0bece7419578a5648e69c8609e`，SourceSHA256=`a06fb479b4098d21c60a71c10e442f8196fc18d3ef9a3cc7e2c0eb0a62a868e0`。开始时无运行中的用户进程。用户原工程路径未提供，因此**没有原样复现每起点200ms整幅视频冻结，不能宣称找到了其唯一根因**。

已证实的旧链路是 `_position_changed → _apply_project_playhead → cues_at → _follow_playhead_selection → select_cue(hydrate=False) → controller.set_selection_scope/select_cue → revision._capture_render → _select_cue_ui → timeline.set_selected/invalidate_ranges → table.selectRow → scrollTo(PositionAtCenter)`；随后整幅时间轴缓存重新绘制。旧验证工程的generation_metadata放入短fixture后，在当前其余代码上重放旧playback模块，得到下表。这是模块重放，**不是旧EXE整体benchmark**。数值为各函数所有调用P95/max，包含嵌套，不能逐行相加。

|步骤/函数|旧模块重放P95 / max ms|最终冻结包P95 / max ms或计数|
|---|---:|---:|
|active查找 `cues_at`|0.0105 / 0.0459|0.0119 / 0.0930|
|正式跟随 `_follow_playhead_selection`|13.9555 / 15.0248|0次；改被动 `_update_active_cues` 0.8688 / 1.5316|
|正式controller `select_cue`|14.8079 / 14.9128|0次|
|重复不可变快照 `_capture_render`|12.7171 / 12.7430|GUI 0次，后台提前准备|
|`_select_cue_ui`|1.5395 / 1.5636|0次|
|时间轴 `set_selected`|0.3618 / 0.3845|0次|
|Qt `selectRow`|0.2509 / 0.4049|0次|
|Qt `scrollTo`|0.0707 / 0.0763|0次|
|selectionChanged编辑/属性面板/样式解析|实测0次（旧hydrate=False屏蔽部分面板，不能假称这些是200ms来源）|0次|
|ASS整轨/自动保存/视频seek|实测0次|0次|
|缩略图/波形刷新|实测0次；media统计项主要是多轨预览状态查询|实测0次|
|整幅时间轴 `_paint_timeline_contents`|28.7989 / 31.9688（延后paint，不在上述handler里）|无边界整幅重建；局部 `_paint_timeline` 1.0367 / 1.6123|
|Web已有配置 `configure_prepared`|不适用于该原生基线|0.0123 / 0.0159|
|Web配置调度 `_ensure_web_live_preview`|不适用于该原生基线|2.3102 / 2.6421|
|字体加载/HTML编译/PNG解码|分开后台探针确认|边界GUI 0次|

Web专项探针另发现两处开销：温热Web仍排队Qt备用位图（29次结果最终丢弃，改掉后边界P95从31.89降到13.37ms）；225ms短cue跨界使旧worker误判结束并反复创建页面（126–151ms/page_load）。修复线程退出所有权、预建当前+2节点、后台首帧解码后，最终只有一个页面、31次预建cue命中。冻结首次冷页面1.54秒发生在暂停预备期，单独保留，不算作播放起点延迟。浏览器截图传输约60ms/帧，极短cue首帧仍可能晚到，属于未关闭项。

完整每阶段计数、函数统计与最慢边界逐调用记录在[cue-boundary.json](../../../examples/web-themes/balatro-20260911/verification/cue-boundary.json)；同目录两个`*-raw.json.gz`保存原始所有调用与GUI heartbeat。`nodes`分类含低成本audio.configure，不能把该分类总数误报为WebView创建次数。

### 2. active/selected状态与交互测试

播放态由按时间排序索引读取，保持每轨active cue；列表专用paint role、时间轴旧/新cue矩形显示被动高亮。编辑selected只由人工/审核触发。当前+2条预解析快照、96项缓存与单页6节点池提前准备；播放更新不写工程。双轨仅更新变化轨的active状态；多Web层同时呈现不是本次补齐的能力。

源码8组合全部32起点/约7.65秒/音量0通过。下表P95/max单位ms；每组selected保持、无编辑副作用、结束后人工点击可编辑：

|轨道|列表+工具|仅列表|仅工具|全关|
|---|---:|---:|---:|---:|
|单轨|4.55 / 4.65|5.05 / 5.14|4.68 / 17.17|3.43 / 3.57|
|双轨|6.04 / 20.87|4.40 / 5.25|4.90 / 5.55|6.16 / 6.38|

冻结双轨Web复核同样通过。定向回归包括ownership8、caption7、round22六、round23三、round27十一、手动选择一、异步预备一；P1机制/动作/旧恢复26项、旧重试真实UI2项、新审核阻断真实UI1项通过。未以这些代替全仓测试。

### 3. 修复前后frame delta和阻塞

以下UI frame delta是`_apply_project_playhead`回调间隔，**不等于屏幕视频帧间隔**；handler耗时、GUI心跳和可见像素分别统计。

|场景|边界handler P95 / max|边界UI delta P95 / max|普通UI delta P95 / max|GUI心跳 P95 / max|
|---|---:|---:|---:|---:|
|初始原生短fixture|5.5604 / 6.2823|18.2645 / 23.4236|27.6286 / 56.7432|9.1267 / 49.3535|
|旧模块+真实旧元数据重放|17.2012 / 17.3287|19.2332 / 29.6626|27.9469 / 57.0353|19.1489 / 58.1763|
|最终源码双轨Web+旧元数据|6.9766 / 7.1677|34.1334 / 37.7848|26.8437 / 60.5450|12.3343 / 59.4972|
|最终冻结双轨Web+旧元数据|7.2888 / 7.7486|38.9242 / 41.7452|24.7614 / 54.0148|10.7471 / 56.9498|

原始旧包没有可比WGC像素基线，不能写成“可见200ms→16.7ms”。最终源码与冻结WGC均逐帧读取60Hz视频中的帧号：有效率100%，30边界P95/max16.667ms，381普通更新P95/max16.667ms，未见≥180ms周期停顿。最终冻结非边界一次`mpv.observed_property`48.94ms，整个apply最大51.12ms；没有把它隐藏成“全GUI最大7.75ms”。短cue门通过不代表原素材或所有非边界长尾已修复。

### 4. Balatro主题传递账本

完整原始prompt字符串的UTF-8 SHA256在输入及A/B/C的艺术契约、DesignSpec、源码、实际预览12阶段均为：

`34a8040937bab67ada5587d110fc95f205373bdc0990a77d8baa1c79e1fbf993`

每阶段保存同一5项参考文件hash；cache包含raw prompt、参考内容hash与`caption-creative-source-1`版本。艺术契约、design与源码逐项核对Balatro及`chips-stack / mult-flame / joker-mark / foil-shimmer / card-slider / crt-local`，不通过即停止。实际预览绑定文件hash和当前源码hash；预览、要求、参考或源码改变均使旧审核失效。像素层主题服从由助手实际读图判定，不以class名称代替画面。

|候选|作者源码SHA256|已审核预览组合SHA256|
|---|---|---|
|A|`8d694b3a3b1f7c02b840d18ac5b9fab8f653df685d5f39754b8518720c79d843`|`38de765beab126067e5857d4bc82bb9becf556585908d7c3396f614972a30e56`|
|B|`bbcf018c5c990edd3c049f21b400bff25f50de8a534b3cd0845e9c25a8aaa216`|`d2bc7c09b566558496fd4890a16f70eba7b28e686444558fddb3eea1009761d3`|
|C|`6aa70fc5aeb0cc01eac85b47d36f0eb5727ce36d734a73a9255f6e4a061e307a`|`49e763419bbccb282ff9921576cbb6c07ccce5cb63352549ce2ded92f5ae625f`|

[完整账本](../../../examples/web-themes/balatro-20260911/ledger.json)含各阶段payload hash、5项reference hash、ColorRole、原始响应及provider_inputs。源码hash是规范化主题JSON，stage payload hash包含额外主题元数据，两者不是同一种hash。旧三稿各用户3/10、accepted=false；历史明确认可的旧Balatro CRT Mult独立保存，未把负例图片当正例。`theme(2).html`未找到，未臆造引用。

### 5. 旧三稿为何落入pressed_ticket

旧主路径先把Provider输出收窄为DesignSpec，限定六个本地structure/fixed-font/material/asset约束，再用同一编译器拼出固定DOM。原三份记录都选了pressed_ticket，于是只剩色板、字体和几项装饰变化；正常概念入口又会用一家Provider加两份本地默认稿凑三张。因此“换Provider”无法带来真正独立构图，也不能由该结果推断Provider审美高低。旧house语汇/缓存brief没有raw要求与参考hash的强绑定。

新请求全部走作者HTML/CSS/MotionSpec，构图名称不再是模板枚举；先输出艺术契约与设计，第二处理阶段只检查/适配作者源码，不替换DOM。当前生成客户端在**同一次响应中顺序交付契约与源码**，不是两次模型请求或“创意确认后再生成源码”的交互；用户要求的独立两轮交互尚未实现。旧编译器仅保留已有旧稿恢复兼容，新生成失败不自动补旧稿。

### 6. 恰好三份新候选与实际验证

[三稿预览页](../../../examples/web-themes/balatro-20260911/index.html)与[完整图文入口](../../../examples/web-themes/balatro-20260911/README.md)提供每稿HTML、可导入JSON、Remotion入口、HyperFrames暂停GSAP工程、1920×1080实际游戏全图、1:1细节、正例同屏及入场140ms/保持1500ms/退场2850ms三帧。

|方向|结构/动作|源码|3秒成片|冻结Studio实录|
|---|---|---|---|---|
|A 抽卡锁轨|竖置牌组→宽Joker滑轨锁定→反抽|[HTML](../../../examples/web-themes/balatro-20260911/A/theme.html) / [Remotion](../../../examples/web-themes/balatro-20260911/A/Remotion.tsx) / [HyperFrames](../../../examples/web-themes/balatro-20260911/A/hyperframes/index.html)|[A](../../../examples/web-themes/balatro-20260911/A/preview.mp4)|[A](../../../examples/web-themes/balatro-20260911/A/studio-preview.mp4)|
|B 红蓝结算|字幕接入蓝筹码×红倍率=结果的分体构图|[HTML](../../../examples/web-themes/balatro-20260911/B/theme.html) / [Remotion](../../../examples/web-themes/balatro-20260911/B/Remotion.tsx) / [HyperFrames](../../../examples/web-themes/balatro-20260911/B/hyperframes/index.html)|[B](../../../examples/web-themes/balatro-20260911/B/preview.mp4)|[B](../../../examples/web-themes/balatro-20260911/B/studio-preview.mp4)|
|C 稀有压印|开放四角压台/JOKER副牌/foil随卡角联动|[HTML](../../../examples/web-themes/balatro-20260911/C/theme.html) / [Remotion](../../../examples/web-themes/balatro-20260911/C/Remotion.tsx) / [HyperFrames](../../../examples/web-themes/balatro-20260911/C/hyperframes/index.html)|[C](../../../examples/web-themes/balatro-20260911/C/preview.mp4)|[C](../../../examples/web-themes/balatro-20260911/C/studio-preview.mp4)|

只有一次集中美术修订。Astra实际查看全图/关键帧/1:1/正例后内部主题评分A8.2、B8.8、C8.2；不是用户评分。技术修正另包括长文字最窄祖先测量以及C共面描边3D合成争用，不借技术适配重新设计。

每稿通过共享paused GSAP、逆序seek可见误差阈值（不声称bit-exact）、100/300/500ms短cue阅读、长中文、hard-end、六张Remotion生产帧。3秒30fps/90帧ProRes4444真实编码后取六帧与LIVE比较，可见MAE最大A0.04580、B0.49797、C0.33268（阈值<3）；不是仅HTML可打开。独立Remotion入口另实采45帧MAE0.05265/0.02943/0.08379，使用`useCurrentFrame + interpolate`驱动共享时间轴。正式视频由生产SubtitleOverlay后端导出。

冻结Studio每稿实际静音播放3.157秒，WGC原生画面/录屏、Web worker存活、selected保持通过，分别48/48/47张LIVE帧；平均61.07/60.09/61.16ms，最大145.25/92.31/78.81ms含首帧。正式工程未应用；没有声称冻结EXE的“压制成片”按钮又做了一次生产导出，冻结验收是Studio短播，真实编码证据来自相同源码的生产后端。

### 7. 三稿颜色/材质/动作契约

[A契约](../../../examples/web-themes/balatro-20260911/A/contracts.json)、[B契约](../../../examples/web-themes/balatro-20260911/B/contracts.json)、[C契约](../../../examples/web-themes/balatro-20260911/C/contracts.json)各包含六用途ColorRole、MaterialContract与MotionContract。base60/primary23/contrast12/highlight5为设计面积目标，support/shadow归入base，未做像素面积百分比认证。

A以深墨牌面、蓝字/筹码、红牌组/倍率、暖纸边呈现纸纤维与压铸轨道；B以分体红蓝计分和局部印刷CRT为材质主体；C用开放槽、局部虹彩/扫描线和倾角对应foil位移。三稿均三层字芯/深内描/浅外描与接触阴影，簇外透明；火焰限倍率区，有限动作无随机粒子/无限CSS动画。Crystal只新增透底/折射/切面/色散/表面反光检查，本轮没有生成Crystal。

### 8. 谁实际看到像素

|参与者|本轮实际状态|可否称视觉试稿|
|---|---|---|
|当前Astra助手|工具实际读取用户两张负例、认可旧Balatro图、新稿全图/细节/三帧/正例对照和原生Studio截图；直接撰写三稿|是，助手直接创作与读图；非CLI调用|
|Agy|外发本地图片的审核命令被自动审批拒绝，执行0次|否，没传像素，也没有完成文本审核|
|Grok / DeepSeek / Codex CLI|没有主设计请求|否，未参与本轮新稿|
|imagegen|Joker资产请求1次，HTTP404，无生成资产|没有成功图像产物|

三稿仅采用清楚的JOKER排印标记与牌角，没有用随手SVG假装Joker插画。客户端对路径/文本与image_url真实base64分别记录，pixels_attached不自动等于pixels_seen_confirmed。本轮原稿由Astra保存为provider-original.txt后再走解析器，无排行榜；26项门包含无效原始响应落盘和单调用测试，真实配置Provider成功端到端请求未验证。

### 9. 未通过项、构建身份与停止边界

- 用户原工程的周期200ms整幅视频冻结尚未复现，不能将已证实的选择副作用和Web生命周期问题当作唯一根因。非边界GUI长尾、225ms短cue首帧迟到、LIVE约16fps仍存在。
- HyperFrames lint/runtime/61动作采样通过；通用layout对多层描边、透明梯度字芯和有意叠层报遮挡/未绘制，全部原始错误保留，完整check未通过。没有为了报告好看抹去失败。
- 自动视觉服务审核闭环未接通；未审稿停在VISUAL_REVIEW。当前Provider单响应“契约→源码”并非独立两轮创意交互。真实新Provider请求未做端到端验证。
- `theme(2).html`未定位，Joker插画未获得，三稿色彩面积不是逐像素认证；人类审美与方向选择尚待用户。原生橙色编辑框仍使用文字代理边界，不保证包住全部装饰。
- 旧round14按钮失败和draft.root teardown在入口HEAD同样出现，保留失败，不扩大修复；首次原生截图探针参数错误、C共面描边帧差、独立入口缺字体等中间失败均保留于tmp，只有修正后结果列为通过。

唯一新包：`dist/caption-balatro-20260911/2ByteASR/2ByteASR.exe`，12,237,563bytes，EXE SHA256=`f3d5dd3c069bef47880a5f8cb2d067fceace93ae1c2194883770b3fa13d249a4`；BuildIdentity=`22f1787aaa0f002bfdae55a757886d5cd50719e7`，BuildTime=`2026-09-11T05:13:20Z`，SourceSHA256=`7debc6d6c7609270ceffc2e44acd8489badac844eaa5dc7ef64705092208c9fe`，528输入；516原文件、268内嵌模块、构建输入与4项Balatro参考资产一致，errors=[]。构建时git_dirty=true来自未跟踪交付和既存dist-prev；生产文件hash一致，未改写dirty标志。13项冻结离线检查0请求通过。配套整个onedir必须保留；没有覆盖用户指定旧包，没有第二次构建。

里程碑：`1affbab`（P0）、`b1ba159`（P1）、`22f1787`（真实UI/冻结审计）。后续提交只保存交付候选、证据和文档，生产源码不变。本轮没有完整ASR、没有超过8秒的自动播放、没有自动应用正式工程。计划保留active记录上述未关闭验收，交付后停止本轮自主实验，等待用户验证与选择。
