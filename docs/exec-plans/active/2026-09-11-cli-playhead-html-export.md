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
- [ ] 完成页现有 token、缩略图、导出信息、操作层级、键盘/失败提示及 125/150/200% headed 截图检查。
- [ ] 定向/相关扩展测试、完整 onedir EXE Build Truth、真实 Studio 的生成/播放/seek/导出/完成页证据；文档、交付记录与提交列表。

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
暂无已确认阻塞。

## Progress
- CLI里程碑：新增类型边界、JSONL终态分流、独立操作token、原始失败状态保留；13新增测试、CLI pipes5/Codex6/重试UI2通过。Qt DLL在sandbox内拒绝加载，获准环境外运行后正常。历史安全摘要在tmp/cli-playhead-html-20260911/request-forensics.json；真实Codex与冻结验证尚待。
- 2026-09-11：读取完整需求、事实源、交付记录、播放/字体/生产解码 ADR 和验证约定；建立本轮计划与验收清单。

- 2026-09-12：真实 Codex 最小生成10.856s成功（一次请求），首个fixture缺字体变量失败单列。低开销112边界基线P95 8.033ms/paint max66.746ms；1ms线程交接试验P95 5.691ms/paint max62.923ms，无200ms复现。同步paint试验使P95退化到11.060ms，撤回普通播放同步paint，仅保留鼠标拖动局部即时反馈。
- HTML剖析：系统Chrome2/3/4页240帧19.208/18.750/18.479s，Headless Shell2/3/4页9.872/6.862/5.390s。准备流程复用只有6.5%收益且增加反向生命周期风险，已撤回。首次完整Headless Shell冷压制132.179s，其中分段渲染105.743s、合成8.671s；最长1689帧分段仅两页导致尾段并发空闲，正在验证官方renderMedia常驻browser四页方案。
- 完成页已实际截图后修正16:9高度及设置页最小宽度耦合，125%可缩至710逻辑宽上下排列；Enter/Esc/复制/播放器失败/移动文件/Explorer select参数8项通过。agy外传截图被自动审批拒绝，按技能回退本地直接看图。冻结验收尚待。
