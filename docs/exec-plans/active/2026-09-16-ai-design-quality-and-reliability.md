# AI字幕设计成功率、视觉质量与使用闭环

## Goal
离线复现 bc35a65354ac4296b61b6986ba6d9d96，纠正规则误判和局部修复链，区分作者与宿主问题；在现有可用服务内受控比较并交付通过新生成、预览、应用、保存、新进程重开、实际短片导出的独立验收包。

## Non-goals
不修改已正常的轨道、音频、删除、重链接、词库；不改用户数据格式、默认Provider、默认包或启动器，不push。历史严格播放门如实保留，不扩张为本轮额外阻塞。原始请求/响应只读保留，不使用外部视觉审核。

## Acceptance criteria
- [ ] 原父/子请求、prompt/schema、调用栈、两项错误的准确路径/上下文与修前后证据。
- [ ] 运行、安全、设计约定、视觉判断分开；首帧按合成与时间线判断，短cue适配；材质不按标签树模板拒绝。
- [ ] 聚合独立问题、受限局部事务及diff，合法候选独立保留；父时间/取消/身份/调用预算不丢失。
- [ ] 人工确认主题与历史稿的worker→透明光栅→Studio/导出逐层对照。
- [ ] 现有Provider能力清单、至少两方案三类同题比较、全部结果及代表预览、领先者独立复验；费用未知则记未知。
- [ ] 阶段/逐候选状态、可取消/失败恢复/局部重试；安全完整稿可用。
- [ ] 正常按钮触发真实新生成→本人视觉检查→选择应用→主题/工程保存→退出→新进程重开→实际导出，源和最终EXE验收。
- [ ] 相关回归、固定构建输入、Build Truth、独立完整包及README；当前状态/架构/ADR更新、分块提交。

## Current state
入口 HEAD 04ac4e2，r3生产eff720b / SourceSHA b615b5c372bc6077c3c77d42999810b3da28a18bc24c4658b19b70ae37f4a757。仅既有用户修改 docs/reports/archive/2026-09-12-cli-playhead-html/README.md，保留。r3三稿/15图均视觉拒绝，未应用保存。bc35原件已定位真实用户日志，仅读；测试和派生工件统一 tmp/ai-design-quality-20260916。

## Tasks
1. 原件快照与离线重放、规则及修复事务审查。
2. 渲染链人工主题/历史稿对照，修复实现与回归。
3. 受控服务比较与生产流程改进。
4. 源码完整闭环、独立构建、最终EXE新请求与交付。

## Verification strategy
Qt逐文件offscreen，隔离APPDATA/LOCALAPPDATA；真实窗口使用已有正常入口审计及WGC。Astra直接读有限关键帧/contact sheet和短动画。真实调用最多12次完整生成、6次修复，含最终包；每次先记调用账，不重复未调整缺陷。只经应用现有凭据接口，不输出/导出密钥；不改变用户配置。

## Decisions
当前用户要求覆盖旧计划的首帧opacity硬门、DOM多样性硬门和外部视觉审核要求。没有授权新增代理分工，本轮不委派。旧报告只作历史证据。

## Findings
初步代码确认：first_frame_visibility来自源码层正文祖先class与build.from数值门；MaterialContract目前用字符串包含检查selector，不是真实DOM匹配。单候选重做上下文含旧opacity门与其他稿标签签名，但未带该稿完整源码。待原件重放确认具体触发。

## Progress
- 2026-09-16 已读请求、导航、当前快照、活动计划入口、相关架构/ADR/验证及r3 README；真实调用0/12、修复0/6。
- bc35原件复制及SHA保护，旧验证器离线精确复现：A缺.pixel-block，C标签树相同；子3fc84b1ae7a64d30a481c85308ff27af/Provider9eb6efa13fb045ce8cf76ed6e49791c8仍缺层并触发正文.pixel-text.from.opacity=0。旧子请求用量7433 tokens、16.484秒、费用未知。输入prompt父原件存在；子实际prompt未存，不伪称已保留。源日志/ledger含失败栈。
- 新实际节点匹配同时发现B.particle、C.block被旧子串规则漏检。修复本地事务仅补缺失材质class/装饰，现有节点/正文/属性/层级/CSS保持，单候选结构重做禁止非白名单字体/配色/身份变更。删除逐轨首帧和DOM树多样性门，ADR0038。
- tests/test_authored_repair.py 16 passed（11.79秒），test_caption_creative_pipeline.py 16 passed（2.47秒）；生产入口配置隔离。尚需后续广度回归。
- reference-render首次诊断props缺typography失败保留；改走正式compile_composition_data后reference-render-r2三帧MAE=0，50/100ms首尾及短/长/两行均DOM可读，Astra看contact确认字芯清楚。r3原始未修数值响应不能直接渲染的首次失败保留；按其真正预览ledger源码重放r3-render-r2九帧最大MAE0.000162，其他0，Astra看图重现厚底板、正文偏上和金属贯穿。尚须Studio原生及实际视频，不以相同错图当视觉合格。
- 只读应用服务清单保存provider-inventory.json，默认DeepSeek保持。DeepSeek、OpenAI、custom、百炼显示已配置API；Antigravity/Grok有配置模型，尚不代表实测登录可用；Gemini/xAI无key、Codex无明确模型。本轮仍0/12完整生成、0/6修复。
- 发现旧Balatro revision_feedback（含强制Cubic字与A/B/C物件方案）污染所有主题，改为题材限定；默认材质指导不再预分配纸/金属/CRT。

## Blockers
无。沙箱内PySide6/Shiboken DLL加载拒绝访问，后续Qt检查使用现有本地验证权限，不因此重建环境。
