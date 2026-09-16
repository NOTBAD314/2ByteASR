# AI字幕设计成功率、视觉质量与使用闭环

## Goal
离线复现 bc35a65354ac4296b61b6986ba6d9d96，纠正规则误判和局部修复链，区分作者与宿主问题；在现有可用服务内受控比较并交付通过新生成、预览、应用、保存、新进程重开、实际短片导出的独立验收包。

## Non-goals
不修改已正常的轨道、音频、删除、重链接、词库；不改用户数据格式、默认Provider、默认包或启动器，不push。历史严格播放门如实保留，不扩张为本轮额外阻塞。原始请求/响应只读保留，不使用外部视觉审核。

## Acceptance criteria
- [x] 原父/子请求、prompt/schema、调用栈、两项错误的准确路径/上下文与修前后证据。
- [x] 运行、安全、设计约定、视觉判断分开；首帧按合成与时间线判断，短cue适配；材质不按标签树模板拒绝。
- [x] 聚合独立问题、受限局部事务及diff，合法候选独立保留；父时间/取消/身份/调用预算不丢失。
- [x] 人工确认主题与历史稿的worker→透明光栅→Studio/导出逐层对照。
- [x] 现有Provider能力清单、至少两方案三类同题比较、全部结果及代表预览、领先者独立复验；费用未知则记未知。
- [x] 阶段/逐候选状态、可取消/失败恢复/局部重试；安全完整稿可用。
- [x] 源码恢复用于UI闭环调试；最终EXE必须正常按钮触发真实新生成→本人视觉检查→选择应用→主题/工程保存→退出→新进程重开→实际导出（恢复不能替代新生成）。
- [x] 相关回归、固定构建输入、Build Truth、独立完整包及README；当前状态/架构/ADR更新、分块提交。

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

## 2026-09-16 实测与第二里程碑
- 首轮 DeepSeek/deepseek-v4-pro：UI 1de11c3a770f4ab78e9834b74a9d2f0b，Provider 9e4691dcd1c848aca2e334d89a96ee64，38.844秒、13294 tokens、费用未知；3/3源码技术通过、15张预览。Astra逐张看图全拒：纸张红黑字层错位、金属金字金底反差不足/长椭圆比例差、CRT可读但空板过长。证据 tmp/ai-design-quality-20260916/deepseek-01。
- custom/gpt-5.6-sol 的三次尝试分别为 schema 400（3.141秒）、隐藏1.5秒连接探测超时（未发完整生成）、正式生成传输失败（125.594秒）。均保守计入12次上限，不能列为视觉失败。未绕过服务拒绝。
- OpenAI/gpt-4.1-mini 首次因 Responses 图片块沿用Chat type:text协议报400（2.125秒），已确定性转换为input_text/input_image；下一次正在运行。当前6/12生成尝试、0/6修复，完整账本 tmp/ai-design-quality-20260916/call-budget.json。
- Responses设计交付明确采用JSON模式，完整本地schema仍校验；补用量诊断及父取消丢弃迟到响应。依据官方 https://developers.openai.com/api/docs/guides/structured-outputs 。设计入口取消隐藏连接探测/自动重发，确保每次计费调用由父任务掌握；认证/权限实际错误照常阻断。
- 合格候选独立保留；技术失败候选禁用并可单独重试。预览不再要求外部打分文件，用户明确采用记录local-user选择（不伪造分数），再进入完整动画与独立应用。逐候选浏览器失败隔离；保存重开审计等待正确cue的真正web_live像素，并补普通导出按钮3秒实际导出。
- 已过增量回归：caption_creative_pipeline 18、authored_repair16、material/input-budget8、design_responses2、operation_callbacks1、creative_review_ui1。待进一步专项及实际闭环。

## 2026-09-16 部分候选与合成验证里程碑
- OpenAI正式生成46.313秒/14318 tokens返回三稿，但越界旋转、不支持SVG、缺材质层/禁止data URL，初始0/3技术通过。原自动修复在网络前被输入预算拒绝，账本记录误继承上次usage，不能重复计费；已清空每次调用trace。两次后续局部修复为JSON模式400及2631 tokens/6.016秒返回仍不支持SVG，均保留失败。原始响应不改。
- 百炼0.25秒auth_error停止；Grok360.25秒provider_total_timeout，无正文，无用量，不绕过服务或认证。全部调用原始账本保留。
- DeepSeek第二轮使用新增可执行布局提示与合成游戏背景，与初始比较分开：41.531秒/14242 tokens，A/C技术通过；B非法bounce.out局部修复1.563秒/2237 tokens仍原值，严格diff拒绝。补缓动枚举到精确诊断。Astra看6类实际帧接受C（8/8/7/8/8，简单但清楚的紧凑CRT），拒绝A纸材质不足。UI请求e251f18f75394ea58e84938f7a96a734选C后动画验证通过，但失败B缺subject使摘要KeyError、随后父时限退出；如实记录为流程失败，不能称保存完成。
- 修正摘要容错。45项核心回归17.30秒、2项Qt真实控制器8.90秒通过；7项真实浏览器验证合法淡入/保持/父隐藏/clip/mask/50ms首尾均通过。增量回归不相加冒充独立总数。
- 当前9/12生成、4/6修复（包括网络前拒绝尝试）；已启动第10次DeepSeek独立新生成，保留最终EXE预算。没有改变用户默认服务/凭据。

## 2026-09-16 恢复与导出里程碑
- DeepSeek独立第三轮6000d93c489f460c95b4746503438d6a：34.594秒/13283 tokens，A/B初始技术通过但视觉拒绝；C禁止data SVG URL，2.078秒/1300 tokens修复原样返回，拒绝。修复诊断补上明确期望值与禁止URL说明。纸牌重复字层的破碎在实际浏览器/纯软件与硬件渲染均复现，CDP实际字体SourceHanSansSC-Heavy；同页隐藏副本恢复清楚。尚不能据此泛称所有历史破字都已定位，原图/对照在font-raster*/browser-direct。
- 恢复本轮第二次真实响应作UI修正验证（明确不是新的完整生成）：请求753329bf201f44d9bc9f087e56b3313f，唯一模型修复1f44d9b9f5cd4230ae2157249fdb2d51 / 1.578秒 / 615 tokens，diff仅B.tracks[0].ease，A/C源码保持。三稿真实预览仍拒A/B、接受C。正常按钮应用/保存主题和工程/关闭/新进程重开/正常压制3秒全通过，输出90帧、88,561 bytes，导出10.703秒；Astra亲看原生应用与重开截图、解码中帧、动画关键帧。50/100/300/500ms、长句和显式两行实际合成检查通过，字体Cubic 11常规400。证据deepseek-02-resume。
- 当前保守预算10/12完整生成、6/6修复，后续修复禁发。最终EXE仍须真实新生成；恢复成功不代替新生成验收。13个影响/保护功能测试文件按文件隔离运行；旧契约测试仍要求DOM层级字符串而失败，按已纠正的新规则改期望后27通过。其余主题/Studio AI/轨道删除重链/音频/词库测试均通过。用户README不动。

## 2026-09-16 最终包首次新生成与排版复验
- 独立r4生产064afbe、619输入Build Truth零差异。EXE真实新请求088381b3a3de4ca3977821f612a5f487，DeepSeek 41.875秒/14009 tokens，3/3初始技术通过、0修复；A纸张错位副本、B圆币内竖排过长被拒，C紧凑CRT被接受。41项生成应用保存检查、7项新进程重开导出检查通过；3秒90帧H264，95,369 bytes，20.766秒导出。6帧worker与成片ROI平均差2.57–4.13（有损编码），完整90帧可解码。
- 补看长句发现装饰文字副本和主字层可用宽度不一致，原宿主祖先宽度包含padding。不能以相同错图或整个正文有像素作为每字无裁切证明。修正共享排版为实际content width（扣padding/border），小于1px布局舍入容差避免短句被错误拆行。原r4证据不改；同一主题离线重验50/100/300/500ms、显式两行及36字长句均通过，Astra看原图确认主字与副本完整。12项真实浏览器像素回归20.57秒通过。
- 当前11/12生成、6/6修复，保留最后一次最终r5新生成额度；不以旧响应恢复代替。r4初次闭环通过不代表最终交付已经完成。


## 2026-09-16 完成核对
- 最终r5生产75399bc，SourceSHA efeb82ce9516259ab285b6056204fa5083ed87517f1d3e68c3da9d5596944401；独立完整包、619固定输入Build Truth零差异。最终请求f1ce7ee7f2b84707a15e76f834970d2b不是缓存或恢复，46.906秒/14316 tokens/0修复，55.015秒三稿18预览；Astra拒A/B采用C。
- 41项生成选择应用主题/工程保存及7项新进程重开/真实导出通过；90帧全部解码、六帧worker/成片压缩差2.919–3.243。Astra实际看原生应用/重开、六类预览、长短句及出入场关键帧，36字和两行、50/100ms首尾均清楚。3秒H264 124547 bytes / 导出17.563秒，完整审计175.750秒含人工看图等待。
- 总12/12生成、6/6修复；去重实际报告90245 tokens，费用未知。DeepSeek五次独立生成13/15初始技术、3/15视觉采用，视觉质量仍不稳定；全部结果及16张代表contact sheet进入归档，网络/认证/技术/审美分开。
- 45核心、2Qt、7真实合成探针、13文件117保护功能回归、最终12共享排版像素回归、TypeScript检查通过。没有跑全库，历史严格播放门继续开放。
- 首项证据的边界：bc35历史子实际prompt未存，报告明确缺失并提供代码路径重建；原件hash不改。源码是恢复调试，真实新生成最终验收在r4和最终r5分别独立完成。旧plan中“源和最终EXE”已明确为这两种不同验证，不伪造源码新生成成功。
- PROJECT_STATE、Studio/packaging、ADR0038与KNOWN_ISSUES已更新。默认包/启动器/Provider、用户数据契约和已有README修改保持，不push。用户明确授权的本轮独立包交付完成；质量随机性和外部服务限制如实交付，不以其他测试数量掩盖。
