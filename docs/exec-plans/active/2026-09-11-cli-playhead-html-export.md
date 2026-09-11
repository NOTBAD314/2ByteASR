# CLI、播放头与 HTML 压制后续回归

## Goal
承接 428cd34/c482ab2 已验证预设、字体、生产解码成果，按用户完整需求定位两次 CLI 失败、字幕边界与 seek 延迟、HTML 透明层性能及压制完成页；先取证再修改，源码及真实 onedir EXE 复验，分阶段本地提交、不 push。

## Non-goals
不改用户原工程/配置、ASR/schema、PlaybackClock 权威、ClipTimeMapper、多轨语义及导出总体边界。不降画质/帧率、不删除动画、不将缓存热跑冒充冷跑，不覆盖上一轮有效证据。

## Acceptance criteria
- [ ] 两个 request id 安全状态时间线、取消来源、dict 触发行和输入结构；独立 operation/token/generation，迟到回调隔离；类型矩阵及真实 Codex CLI 最小生成。
- [ ] 分层低开销诊断：mpv、Clock、输入、playhead 更新/paint、cue 查询/切换、GUI stall；连续跨至少 100 边界的 P50/P95/P99，P95 <8ms，播放头无 >50ms 周期冻结。
- [ ] 实际点击/连续点击/拖动、双向、暂停/播放、native/HTML 的端到端分位数；最新请求合并、最终 exact、播放状态与多轨不退化。
- [ ] HTML 内部阶段剖析及 2/3/4 并发实测；1080p60 冷压制目标 <90s（理想 <60s），热缓存另报；未达标提供量化剩余瓶颈。
- [ ] 字体/透明度/布局/持续材质/动画生命周期关键帧等价；普通与静态高级回归不劣化 >10%；2GiB 有界缓存、取消/重试/原子发布保持。
- [x] 完成页现有 token、缩略图、导出信息、操作层级、键盘/失败提示及 125/150/200% headed 截图检查。
- [x] 定向/相关扩展测试、完整 onedir EXE Build Truth、真实 Studio 的生成/播放/seek/导出/完成页证据；文档、交付记录与提交列表。

## Current state
入口 HEAD 428cd34，工作区仅未追踪旧备份 dist-prev-8f242df-prebuild/（保留）。上一轮独立包 c482ab2；默认入口仍 99df3e1。完整需求保存于本轮附件；不把旧报告指令自动视为本轮授权限制。

## Tasks
1. 追踪日志并复现 CLI 解析/取消。
2. 先测现有播放头/cue/seek 实际调用，再按热点修改。
3. 剖析完整 HTML，实测优化并核对像素。
4. 重做完成页并以真实截图微调。
5. 回归、阶段提交、独立打包与冻结复测、交付。

## Verification strategy
所有写入和合成配置在 tmp/cli-playhead-html-20260911；用户日志仅只读查询，不输出凭据/完整私有字幕。Qt 逐文件 offscreen；性能运行不同时构建或跑其他媒体基准；UI/冻结门由正常入口审计。保留失败和未测指标，源/包/冷/热分别标识。

## Findings
- 两个历史请求：Grok 23:29:48.075 → 23:31:17.490（89.415s）；创意入口把89秒deadline作为cancel_check，非用户按钮路径会被标取消。DeepSeek 23:32:25.907 → 23:33:34.212 FAILED，23:40:03.965忽略草稿又标CANCELLED。历史日志没有worker/token ID和完整traceback，不能补造。
- 保存的DeepSeek原响应本地重放精确落在428cd34 `web_theme.py:704`，`appearance=dict(payload.get("appearance") or {})`；第一候选appearance为19字符描述字符串，非JSON对象。其他候选同时有MotionSpec非法类型/范围，类型错误清晰后仍应拒收，不能擅自替作者改稿。
- 原生112边界基线：handler P50/P95/P99=2.751/4.496/4.925ms，最大19.039ms；双轨HTML=4.894/9.619/10.646ms，最大23.824ms；HTML GUI心跳最大72.375ms。未重现200ms，不宣称该用户现象已关闭。详细调用时序与屏幕视频位于本轮tmp/boundary-before和boundary-web-before。
- 上轮有效 57.55s 样本：native 11.69s、静态高级 29.17s（首轮40.10s）、HTML 221.48s；HTML 渲染 202.631s / 2575 活动帧。c482ab2 冻结分别12.121/31.373/228.746s。
- 两个 request id 均在用户 SubtitleStudioPreview/logs/theme-drafts 下定位到 request.json；正在核对配套事件与 traceback。

## Decisions
旧预设计划及 cue-boundary 计划的未决项继续保留；本轮不以短合成项目未复现推断用户现象已解决。

## Blockers
原用户200ms未复现；HTML边界P958.112ms超过8ms，严格50ms绘制与HTML逐输入一帧门仍有离群值，新AI夹具非边界GUI心跳112.112ms。最终HTML冷110.590s未达90s，源码PNG65.439s/后续串行ProRes20.309s。临时PNG未受全局2GiB约束；本机mpv原始帧PTS缺失；旧成片入场相位差与隐藏V1/trim/移动完整headed矩阵未全闭合。各原始失败与边界在交付报告保留，计划继续active。

## Progress
- CLI里程碑：新增类型边界、JSONL终态分流、独立操作token、原始失败状态保留；13新增测试、CLI pipes5/Codex6/重试UI2通过。Qt DLL在sandbox内拒绝加载，获准环境外运行后正常。历史安全摘要在tmp/cli-playhead-html-20260911/request-forensics.json；真实Codex与冻结验证尚待。
- 2026-09-11：读取完整需求、事实源、交付记录、播放/字体/生产解码 ADR 和验证约定；建立本轮计划与验收清单。

- 2026-09-12：真实 Codex 最小生成10.856s成功（一次请求），首个fixture缺字体变量失败单列。低开销112边界基线P95 8.033ms/paint max66.746ms；1ms线程交接试验P95 5.691ms/paint max62.923ms，无200ms复现。同步paint试验使P95退化到11.060ms，撤回普通播放同步paint，仅保留鼠标拖动局部即时反馈。
- HTML剖析：系统Chrome2/3/4页240帧19.208/18.750/18.479s，Headless Shell2/3/4页9.872/6.862/5.390s。准备流程复用只有6.5%收益且增加反向生命周期风险，已撤回。首次完整Headless Shell冷压制132.179s，其中分段渲染105.743s、合成8.671s；最长1689帧分段仅两页导致尾段并发空闲，正在验证官方renderMedia常驻browser四页方案。
- 完成页已实际截图后修正16:9高度及设置页最小宽度耦合，125%可缩至710逻辑宽上下排列；Enter/Esc/复制/播放器失败/移动文件/Explorer select参数8项通过。agy外传截图被自动审批拒绝，按技能回退本地直接看图。冻结验收尚待。
- CLI回调补充提交462a8a8：请求ID与generation双检查，取消后等待唯一终态回收；真实Codex源码10.856s成功。两轮CLI相关回归通过。
- 最终源码seek：native暂停单点P50/P95=20.000/24.836ms、播放21.587/61.988ms，暂停drag19.977/25.876ms；HTML双轨暂停22.342/57.049ms、播放34.314/65.225ms，暂停drag18.877/37.196ms。两种各56终态、各520鼠标到paint样本，暂停精度<=1帧、恢复原播放状态全部通过。T5是mpv已观察目标帧，不冒充物理显示扫描；热样本已移除误标cold字段。
- 正式1ms线程交接租约与单tick几何复用：HTML112边界P50/P95/P99=2.428/6.913/8.782ms，移动paint最大74.705ms，GUI心跳最大58.292ms。严格50ms门失败，保留时序。
- CSS新增animation对象须等待pause完成，拟合缓存改按对象身份失效；修正前CSS正反向可差84.649/255，修正后73帧倒序完全相同。发现中文Chrome默认monospace=NSimSun，Headless Shell=Courier New；用合成中文参考页读通用字体并在各导出context导航前设置CDP字体配置，作者字体栈不改。最终CSS浏览器MAE最大1.060/255、GSAP0.475/255，均无可见/透明空帧状态不符；CSS/GSAP各73倒序像素差0。
- 完成页独立窗口主题刷新曾丢失应用14px字体基线，已修并通过原有2项布局测试。准确DPR1.25/1.5/2.0的宽/中/710窄窗口、缩略图、完整文件名tooltip、Enter/Esc/复制/启动失败/移动/Explorer选择8项均通过；窄窗口允许纵向滚动到全部操作。最后需Slate真实截图与冻结检查。
- ecb54bc首包完成557输入/545原文件/284编译模块Build Truth零差异；包内真实Codex10.759s一次请求成功，三条57.55s完整压制和完成页均通过。最终检查发现旧stdout.readline使静默编码期间取消无法及时处理；新增独立50ms取消/watchdog检查并调用现有stop_process_tree。静默孙进程测试先失败再通过；真实HTML渲染取消359.7ms返回、原MP4 SHA不变、所有已记录Node/Chromium子进程退出、临时目录清空。为纳入此必要修复构建r2，首包与证据保留。
- 冻结r2复核纠正上一条“完成页均通过”的范围：三条完整视频通过，但静态高级的completion_preview=false，完成页展示门不应算通过。原因是static_caption_export未转交校验返回的缩略图及receipt；现补齐，并把真实preset-export审计的缩略图存在性升级为硬断言。需源码静态headed验证后提交、构建r3，r1/r2仅作为中间验证证据。
- 静态receipt源码正常入口完整压制、四范围/幂等/保存重开及缩略图硬门通过，completion GUI 5.895ms；receipt/Studio export/静默编码取消三文件定向复测全部通过。代码修复后构建r3，再跑冻结播放/seek/多轨及三路径压制。
- r3 Build Truth零差异、真实Codex10.928s成功、native11.624s/static30.056s/HTML104.679s全片通过。源码静态完成截图本地复看发现帧率0：prepared_video_job会replace任务，static给completion_metadata重新赋值断开与原任务共享的receipt。改为update与native/HTML一致，新增60fps/1080p显示硬门；补源码全片后须构建r4。r3保留为中间证据，不能称最终完成页验收。
- 源码source-static-receipt-v2全片29.817s，新增60fps/1080p及封面硬门通过，实际截图再次本地检查。r4只补该receipt共享问题及审计断言，渲染器像素代码不变。
- r4包内真实CLI11.046s、生成主题32cue实际Studio渲染/编辑门通过；实际鼠标原生一帧反馈门通过，HTML存在>1帧尾样本，112边界两种均P95<8ms但paint>50ms。原生暂停单点发现172.372ms异常（非mode首点）：T4 7.374ms/T6 19.820ms/T5 172.372ms，T6先于目标帧导致sync_timer提前恢复150ms。新增可控mpv事件序列测试先失败（150!=16），修为T5与T6齐备才恢复；该测试与Clock/mpv/scrub共四文件通过。需源码实际鼠标复验后构建r5，保留r4失败样本。
- 修正T6早于T5的源码真实鼠标复验：native暂停单点P50/P95/P99=20.827/32.416/32.416ms、播放20.726/38.708/38.708；HTML暂停24.340/57.283/57.283、播放35.222/39.404/39.404。各56终态/暂停精度/状态恢复通过，HTML输入反馈max16.910ms稍超一帧（原生8.089ms），严格反馈门继续开放。冻结审计再加入实际observed video PTS的暂停一帧检查，避免只验证Clock目标。
- 最终候选r5=6fa3f8c，557输入/545原文件/284编译模块/4资源Build Truth零差异。包内Codex真实一次12.045s成功；普通11.526s、静态28.987s、HTML冷104.821s完整57.55s压制及60fps/1080p/封面完成页通过。冻结112边界native P95 3.020ms/max paint49.528ms，HTML P955.993ms/max paint72.637ms；HTML严格50ms门失败。真实新AI主题32cue详细探针P9518.933ms（16.7门失败），功能/编辑/生命周期门通过。
- r5鼠标：native暂停/播放单点P9532.942/40.420ms，HTML67.472/55.338ms；各56终态/Clock落点/恢复状态通过。鼠标反馈max native7.070ms、HTML29.422ms。新增原始视频PTS门失败原因为本机mpv未提供video-frame-info/pts（全为null，官方仅承诺近似frame info），不把Clock冒充视频PTS；另做只读mpv截图与独立解码源帧匹配作为正确性补证，不将截图运行作为性能基准。
- 独立成片解码确认r5三条3453帧/60fps/三尾帧/音频decoded SHA一致/各20cue有烧录像素；但与上轮HTML实际帧对照发现frame60 MAE13.614，出场显著提前，r5 HTML视觉门撤销。根因：CSS拟合仅按out/exit等命名判出场，作者wt-dealer-retrieve/wt-claw-grab虽结束时间对齐--wt-dur却被计入entryEnd，使已响应cue时长的动画再次缩放到约0.635倍。修复把延迟且结束对齐cue尾的有限动画归入尾段；单独浏览器矩阵之前两边都用了同一错误拟合，因此跨浏览器一致并不能证明符合作者原时序。需要重跑真实冷/热全片、旧成片对照和矩阵后构建r6，旧103/104s结果只能作中间性能证据。
- CSS作者尾段修正：真实浏览器七时长100/300/500/1150/1500/3000/6000ms，旧实现保持段七项失败，修后七项通过；完整源码冷107.045s/热18.189s，frame60本地看图恢复原作者居中完整卡片。最终73帧矩阵与旧成片多时刻对照进行中。
- 修正后CSS/GSAP各73时刻浏览器最大可见区域MAE1.150/0.475，正反向最大0.031/0，透明状态不符0；CSS严格逐像素零差异不成立。旧有效HTML与修正源码68帧bottom530 RGB MAE均值0.800、最大4.626（frame1517入场首帧），局部相位有差，不能称全部仅编码噪声；frame60保持段已恢复，作者七时长保持/原退场delay通过。保留旧相位差作为视觉等价未完全关闭项。
- r6最终包复测：CLI11.194s真实一次成功；普通11.620s/静态28.606s/HTML冷110.590s。原生112边界P952.897ms/paint最大49.736ms通过；HTML P958.112ms/paint66.212ms两严格门失败。HTML鼠标最大45.959ms、播放单点P9571.459ms，不能用r5较好样本替代。新AI主题32cue七功能/边界门通过、handler P957.243ms，但普通GUI心跳最大112.112ms保留。最终独立解码/多轨复核与文档收口进行中。

- 最终r6=22dce5c，构建106.316s/Build Truth零差异；CLI11.194s，普通/静态/HTML 11.620/28.606/110.590s，三条完整独立解码及完成页通过。112边界和56×2操作的全部分位数、通过/失败与视频PTS不可测说明已入[交付记录](../../reports/archive/2026-09-12-cli-playhead-html/README.md)。151项Python回归、七时长浏览器回归通过；保留严格未关闭项，不移completed。
