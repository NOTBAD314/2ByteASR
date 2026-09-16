# Minecraft动态设计与MotionSpec冲突

## Goal
离线复现8aa7c98cd3b74918ad9b37d3fe2538ea的.redstone-text.opacity冲突，追踪Minecraft原始brief到实际预览的完整链路。先做有明确Minecraft结构、材质与动作的三种动态作品，再适配字幕；在最终独立包用真实新生成和修复重试完成应用、保存、重开、实际导出。

## Non-goals
不改正常轨道、音频、删除、重链接、词库及用户数据契约；不覆盖默认包/启动器，不改变默认Provider，不push。旧严格性能门如实保留。本轮不再将通用绿色CRT作为视觉通过案例，不重跑纸/金属/CRT比较，不引入外部视觉审核或固定模板替代AI。

## Acceptance criteria
- [ ] 原件只读保留，brief/prompt/原稿/编译/预览对应关系及本轮之前包身份明确。
- [ ] 同节点属性顺序动作合法；真实重叠、selector别名、循环/阶段/时长换算统一预检，精确诊断track/节点/属性/时间。
- [ ] mount/seek/倒退seek/重试/关闭重开与三候选实例隔离；失败修复不污染合法同伴。
- [ ] 方向卡片展示实际完整主体、提供真实连续动画及全画面占比查看；整体重做方向与技术局部修复分开。
- [ ] 方块搭建、红石机关、末影空间三个可运行且明显不同的Minecraft动态方向，Astra查看连续动画及无字/含中文/游戏合成。
- [ ] 至少一个达到本轮视觉标准；正常作品后验证短长句、多行、极短cue，保留动作及主题。
- [ ] 最多6次生成、6次修复（含最终包），现有授权凭据接口、同题比较、全结果/用量/费用未知明确。
- [ ] 最终EXE真实新生成及“重试主题代码”、应用、主题/工程保存、新进程重开、实际导出通过；相关回归、Build Truth、独立包及作品优先交付。

## Current state
入口HEAD17789e9，最新r5生产75399bc / SourceSHA efeb82ce9516259ab285b6056204fa5083ed87517f1d3e68c3da9d5596944401。既有用户修改仅docs/reports/archive/2026-09-12-cli-playhead-html/README.md，保留。用户明确否定上一轮CRT审美结论；不沿用为Minecraft质量证据。本次附带一张方向选择截图，文中第二张CRT与上轮包内证据可对应；README(2)未以独立附件路径提供，先读取实际r5 README继续。

## Tasks
1. 请求8aa7离线取证、旧runtime精确重放与brief链路核查。
2. 统一属性时间所有权、预检与生命周期；限定诊断修复和正常重试。
3. 调整创作引导、完整重做入口及连续方向预览；先设计作品，再适配。
4. Minecraft同题真实比较、拒绝及改进、三方向动画与实际合成。
5. 最终包新生成/重试/保存重开导出、回归、治理文档和交付。

## Verification strategy
测试隔离APPDATA/LOCALAPPDATA与offscreen；用户原件只读。浏览器实际节点、运行时间区间、动作地图和正反seek像素互证；连续作品短视频完整查看，不以少量静态帧证明动作丰富。原生UI与最终EXE审计要保留失败和身份。全部临时工件在tmp/minecraft-motion-20260916。真实调用先建6/6预算，修前离线，不原样重复调用。

## Decisions
用户本轮要求优先于2byteskill旧“字幕先行/一个环境动作/三轮局部修复”准则；支持整体创作与分层因果动作，精确技术patch仍冻结非修复范围。保留现有共享GSAP MotionSpec，Remotion负责生产合成，不另造动作时钟。不委派代理。

## Findings
原brief完整为“Minecraft像素风格”，原prompt中没有整段纸/金属/CRT测试brief，但通用布局参考明确含“不对称纸角、币缘与文字组合、无底板CRT”并给固定bottom/94%/padding例子。原稿照搬该布局；Minecraft元素在作者源码阶段已退化成少量无纹理块、红线和紫点，不能先归因宿主丢节点。原始父生成54秒左右，历史唯一局部修复仅A材质selector，与B冲突无关（详细原调用在只读snapshot）。

旧runtime真实浏览器重放3秒/50/100/300/500/1500/5000ms，仅500ms报错。B opacity依次为build[0,.06]、breathe[.29500000000000004,.42500000000000004]、resolve[.425,.46249999999999997]秒；合法共享边界浮点误差5.551115123125783e-17被严格重叠比较误拒。实际命中DIV.redstone-text（DOM索引3），错误track为2；timelineCount=0，排除旧实例残留。Python按selector/phase检查所以放行。重复mount不是此例根因，但仍需生命周期与别名回归。

## Progress
- 2026-09-16：真实生成已用5/6、局部修复2/6；另有两次本地发送前拒绝（预算/RE2 schema），保留原尝试及dispatched=false证据。第二次DeepSeek三稿离线技术修正后均能渲染，但A平面方格/孤立招牌、B机关零散、C紫色纹理占据整幅，Astra全部拒绝。gpt-4.1-mini三稿技术失败；Gemini CLI尝试工具被其权限策略拒绝，未放宽权限。Astra第5次于146.453秒远端断开、无返回正文或usage，不算视觉失败。最后一次完整生成留给新独立EXE。
- 误判/传输修复：design_spec没有必填theme，缺失时不再误拒，art_direction_contract仍强制Minecraft；仅新增有限ease back.out(1.7)，保留碰撞回弹。Gemini明确auto-denied/no-output stderr立即终止，step_update实际usage纳入记录。Responses增加单次SSE、完整终态/正文一致/usage/取消检查，无静默付费重试；依据OpenAI官方Responses事件协议。47项协议/CLI/schema/运动测试、27项既有流式/身份/预算/重链接测试通过；轨道/删除/音频/词库62项通过。未重跑全库。
- 创作/预览实施：移除通用纸角、币缘、CRT示例及无关历史反馈；Minecraft主题单独保真，先6秒作品再适配，取消强制下三分之一构图。三方向完整24fps/144帧视频与12fps窗口循环、放大细节/真实全画幅标识已接入，完整重做与局部修复分开计费。23项创作/UI、28项预算/身份/应用、21项CLI/时序测试通过，实际Qt动画播放及关闭销毁通过。尚待新稿的真实审美验收及最终包；不将测试原红石动画视为合格作品。
- 模型比较暂况：DeepSeek第1次在14k输出上限截断，127.938秒/21752 tokens；OpenAI首次实际请求56.297秒/15590 tokens，1次局部修复6.078秒/3126 tokens，三稿仍不满足技术契约，未给视觉分。生成上限改24k并同步输入预算。OpenAI先前本地预算拒绝、agy先前本地RE2 schema拒绝都保留为未发送模型的尝试。agy传输schema兼容修复后正在真实请求。费用未知，6/6总上限未变。
- 原8aa7 B从provider-original到ledger到compiler，cueHtml/cueCss/stageHtml/stageCss/motionSpec逐字段完全一致；tmp/minecraft-motion-20260916/brief-chain.json记录哈希。排除该稿在编译过程中丢失材质/节点/动作。
- P0 第一里程碑：Python/JS 统一整数微秒半开区间及 DOM 目标，局部事务仅开放冲突 track 的 start/end；没有删除动作。47 项相关单测通过。实际 Chromium 原稿 50/100/101/300/500/1500/3000/6000ms 全部正常，27 项 schedule 一致、三实例隔离、随机/倒退 seek、失败清理和新实例重试全部通过（replay-after/result.json）。ADR0039 记录规则；完整 UI 重试仍待最终包。
- 已读取本轮完整请求、AGENTS、当前状态/活动计划入口、Studio架构、验证、ADR0020/0038及r5 README；已定位8aa7原件目录。0/6生成、0/6修复。
- 8aa7原件SHA清单及JSON/文本/有限PNG副本保存在tmp/minecraft-motion-20260916/original；重放插桩只修改派生HTML，未改原稿。replay-before/result.json记录实际冲突区间/节点/track/重复/实例数。当前仍0/6生成、0/6修复。

## Blockers
无；独立README(2)和第二截图未在本次显式附件列表中，不阻塞已有请求/原件调查。
