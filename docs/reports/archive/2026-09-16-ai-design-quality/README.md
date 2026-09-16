# AI字幕契约、真实服务比较与独立验收

2026-09-16。r5独立包已通过真实新生成、选用、应用、主题/工程保存、新进程重开及实际导出。此文件保存原始证据和比较方法，当前状态仍以 PROJECT_STATE、源码和实际运行结果为准。[全部试验、请求账本和代表预览](trials.md)。

## 最终交付与结论

运行 `dist/user-acceptance-20260916-r5/2ByteASR/2ByteASR.exe`，完整onedir必须一起保留。0.2.0，生产提交 `75399bcc2a02d67cb738c4a036d71eb598ceb9cd`，SourceSHA `efeb82ce9516259ab285b6056204fa5083ed87517f1d3e68c3da9d5596944401`。619输入、607原文件、322编译模块、1spec及4额外主题资源Build Truth零差异。EXE 12,541,629 bytes，SHA256 `187dbea65137137f040c7f549da76ae6c037482d21aafee1aa57cd2d203706f5`。构建85.651秒；dirty=true来自原有用户文档修改，生产源码已提交。metadata仍沿用stable渠道字段，此独立目录没有提升或覆盖默认发行包。

最终UI请求 `f1ce7ee7f2b84707a15e76f834970d2b`；应用Provider请求 `57cfb1b39c764df78df177c8271f1576`；服务返回ID `1c653d01-73bf-4610-ac05-4b2127cfdf18`。DeepSeek/deepseek-v4-pro，真实新生成46.906秒，8266输入+6050输出=14316 tokens，费用未知，0修复。55.015秒形成三稿18张真实预览。Astra接受C“CRT像素”，拒A套印错位和B过长椭圆。保留全部三稿和拒绝原因。

普通按钮由测试驱动实际点击（不是用户本人鼠标点击），进入真实Provider worker，无resume ledger、无缓存响应或模板替代。41项生成/选择/应用/保存检查、7项新进程重开/导出检查通过。所选id `theme-50ab0d6ac4bb422434d48a90`、主题hash `1bfa01d1b5e0992ca6e6bc8f5140c2ab1647832694a526071e02a7c8872df522` 在主题库/工程/重开保持。自动化结果的user_verified=false如实保留，视觉检查者为Astra，不伪称用户签收。

3秒1920×1080、30fps H264成片124,547 bytes，导出17.563秒；整个审计175.750秒，含约65秒本人看图等待，不能当纯生成耗时。90帧完整解码，6个时刻的worker游戏合成与导出ROI RGB平均差2.919–3.243（0–255域，有损编码容差<5）。Astra检查实际应用/重开截图、关键帧和长短句：50/100ms首尾、300/500ms、36字长句、显式两行均在相应阅读阶段完整可读。3秒主题前约0.3秒是作者CRT揭示，末端快速缩退；它不代表无动画首帧可以空白。有限截图与完整解码不能泛化为任意视频/任意主题的帧时序性能保证。

**推荐本轮继续用DeepSeek/deepseek-v4-pro，并人工选稿。** 5次独立DeepSeek新生成中，首次技术通过13/15（86.7%），首次视觉可用3/15（20%；三次均为C），3/5批次出现可用稿。13张可安全渲染候选中实际接受3张；其余两个技术失败不打审美分。改进后两次独立最终包新生成都选出C并完成流程，但纸/金属没有达到采用标准，不能声称质量已经稳定或三稿全好。OpenAI有效响应1次，初始0/3技术通过；另有一次宿主协议400，不能计作模型审美失败。其他服务没有可评分正文。

本轮共12/12生成尝试、6/6修复尝试（网络前拒绝也保守计数），实际返回且去重的总用量90,245 tokens；无usage调用不按0计，费用全部未知。只有最后一次源码恢复的局部修复被接受，diff仅B.ease；其他修复尝试的协议/输入预算/仍不支持SVG/原样非法ease或URL均保留。已用尽授权额度，没有额外调用。

[最终原始流程回执](final-flow.json)、[Build Truth](build-truth.json)、[保存后原生画面](images/final-applied-native.png)、[新进程重开原生画面](images/final-reopened-native.png)、[worker与实际成片对照](images/final-worker-export.png)。

![最终C的50–500ms、两行与36字真实正文](images/final-lengths.png)

## bc35 故障根因

父请求 `bc35a65354ac4296b61b6986ba6d9d96` 的 Minecraft 像素主题 A 声明了 `.pixel-block` 材质层：CSS存在，HTML实际匹配0节点。这是进入单候选重生成的直接原因。C又被旧“三稿DOM标签树不能相同”门误拒。B的 `.particle` 与C的 `.block` 曾分别被 `.particle-text`、`.block-text` 子串误放行。

子请求 `3fc84b1ae7a64d30a481c85308ff27af`，Provider请求 `9eb6efa13fb045ce8cf76ed6e49791c8`，DeepSeek/deepseek-v4-pro，16.484秒、7433 tokens、费用未知。这是历史调用，不计入本轮预算。子稿仍缺 `.pixel-block`，同时正文 `.pixel-text` 的 build 轨道 `from.opacity=0` 触发 `first_frame_visibility`；它对应正文淡入，旧门只检查源码字段，没有检查合成首帧。两项错误是独立问题。

旧子路径只带旧schema/规则、design_spec及其他候选DOM签名，没有带完整原候选。外层候选id被冻结，内部主题id、名称、字体字号和配色仍能被重写。子稿确实改变了这些值。旧Balatro定向反馈也会污染不相关brief。父prompt/schema原件、父子响应和失败栈存在；**历史子请求实际prompt没有保存**，只能按当时代码重建上下文，不能声称已找回原HTTP输入。

原件位于 `%LOCALAPPDATA%/2ByteASR/SubtitleStudioPreview/logs/theme-drafts/bc35…/creative`，只读。`tmp/ai-design-quality-20260916/bc35-before` 保存原文件哈希及旧门重放，`bc35-after` 保存新规则重放。没有编辑历史响应来制造通过。新规则仍拒真正缺失材质节点，并额外检出旧子串漏检；不再拒合法淡入或相同标签树。

## 修正与保留的边界

运行检查、安全检查、设计契约和审美判断分别记录。取消逐动画轨道opacity首帧门、DOM同构门；MaterialContract按实际节点与作用样式核验。诊断包含精确路径、selector、节点数、预期值及最小修复范围。独立HTML/数值/材质问题一次收集。

模型局部修复只返回诊断叶子的patch，程序保留其他字段，完整重验后再提交；缺材质层只允许必要的add-only节点。保留每次真实输入、原响应、重建结果和diff。非法缓动给出支持枚举，禁止URL说明纯CSS替代方向。修复失败只禁用该候选，已合格同伴保持原hash，可以先预览选择。显式重试沿用原服务、模型和候选身份，有限次数；审美反馈限定CSS/MotionSpec，不允许偷改字体、配色、HTML和其他候选。后者已单测，但本轮没有额度实测付费视觉反馈调用。

HTML/CSS白名单、外部资源限制、宿主隔离、有限字段/数值、动画属性、保存身份、父取消/时限/generation均保留。50–100ms cue使用自己时间区间内的稳定阅读姿态，自身结束清场，不延长上一句。正常cue保留作者入退场。真实合成探针检查父opacity、clip、mask后正文是否贡献像素；它不能替代逐字可读性和审美验收。

Responses设计请求的图片/文字类型改成input_image/input_text，JSON模式明确声明JSON并保留本地完整schema检查；取消隐藏1.5秒readiness和设计自动重发。父取消丢弃迟到响应，但网络库不能保证在服务器已接单后撤销计费。传输依据：[OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)。ASR路由不变。

## 作者问题与宿主问题

人工确认的纸张校准主题，经正式compile_composition_data进入worker与生产Remotion，100/1500/2900ms像素MAE均0。r3真实预览ledger重放9帧，最大MAE0.000162，其余0。相同大底板、偏上正文和贯穿金属条已出现在浏览器，属于作者布局问题，不能让模型补偿一个不存在的Studio偏移。

DeepSeek纸张稿的破碎字形在实际浏览器和不同渲染后端均复现；CDP确认SourceHanSansSC-Heavy已加载。改变weight、paint-order、父transform等没有消除；同页隐藏套印副本恢复清楚，定位为该稿重复字层组合问题。不是“所有像素字体都有缺陷”，也没有证明通用GPU/CFF故障。

宿主已修：失败同伴缺subject导致选用好稿后摘要KeyError；候选失败隔离；Responses协议包装；共享排版祖先content width扣除padding/border并处理不足1px舍入，避免绝对定位字副本与正文换行不同。保留原作者字体字号和源码。r4后补长句读图暴露宽度遗漏，原r4流程成功证据保留，修复后重新构建r5。

实际字体、weight、描边/填充/paint-order、祖先transform/clip/mask/blend、DPR和fonts-ready均进入诊断。生产页和worker用同一字体屏障与共享时间线；最终原生Studio截图需等待web_live接管，不能用启动时的近似LIVE冒充完整样式。导出帧再对照真实worker合成，H264压缩差异另计。

## 比较方法及服务清单

统一三题：A纸牌印刷、B金币金属压印、C CRT/16bit。共同输入为1920×1080、“这次终于找到出口了”、相同本地字体资源及本地安全规则。DeepSeek-01与OpenAI-02可形成第一轮同题有效响应比较；初始参考为测试背景。DeepSeek-02起加可执行布局说明和合成游戏走廊，因此属于改进后复验，不能与第一轮称完全相同输入的盲测。后续三次DeepSeek保持该三题与合成背景。没有引入固定主题模板或额外设计阶段请求。

下表能力来自应用现有注册表，**不等于每个模型已验证支持全部能力**。密钥未显示、复制或导出，默认服务保持DeepSeek。

|服务 / 已配置模型|应用声明图像 / 输出|本轮实测|
|---|---|---|
|DeepSeek / deepseek-v4-pro|图像 / JSON mode|有效返回并完成流程；视觉仍需选稿|
|OpenAI / gpt-4.1-mini|图像 / JSON mode|协议修正后有效返回，三稿均有技术错误|
|custom / gpt-5.6-sol|无图像 / strict schema|schema不兼容、readiness与传输失败，没有可评分正文|
|百炼 / qwen3.7-flash-2026-07-15|图像 / JSON mode|认证错误即停止|
|Grok账户 / grok-4.6|图像 / text JSON|360秒总时限内只有思考、无正文|
|Antigravity / gemini-3.8-flash-high|图像 / text JSON|已配置，本轮预算内未测试|
|Codex CLI / 空模型|无明确模型|未自行选择模型或发请求|
|Gemini / gemini-3.7-flash-high；xAI / grok-4-latest|有目录，无配置key|未测试|

技术失败、协议/网络/认证失败、视觉拒绝分列；无安全预览的稿不打审美分。视觉分数均为Astra本人判断，不是客观质量测量。具体字形、构图、配色、材质及动作理由保存在每轮review.json。全部原始账本位于 `tmp/ai-design-quality-20260916`，机器可读汇总见随本报告的comparison.json。

## 已完成的验证范围

45项核心修复/Responses/候选/视觉事务回归，2项真实Qt候选控制器回归，7项真实浏览器合成可见性探针；13个隔离回归文件共117 passed，覆盖音频、词库、轨道/删除/重链接、主题、字体和Provider输入/传输。旧契约测试首次仍期待DOM层级门而失败，按新规则更新后27通过，原失败日志保留。最终共享排版12项浏览器像素测试通过，tsc --noEmit通过。未重跑全库，不将重叠回归累加冒充独立总数。

源码恢复流程 `deepseek-02-resume`：仅复用本轮第二次真实响应，追加1次局部修复只改B.ease；A/C不变。正常UI应用C、保存主题/工程、新进程重开和3秒90帧导出通过。**这不是新的完整生成验收。** 最终包须另发新Provider请求，其记录见交付段。

## 已知限制

小样本只能支持本轮选择DeepSeek/deepseek-v4-pro，不能宣称普遍最优或每次三稿都好看。纸张副本/金属排版仍常视觉不合格；建议先看全部候选、实际中文及长短句，再采用。安全完整稿能独立使用，但技术通过不等于审美合格。

现有Provider认证、传输或超时问题未绕过。无用量返回的失败不能按零token计费；没有实际费用字段，统一写未知。旧50ms交界旧字、严格播放四门和冷启动近似LIVE限制仍由KNOWN_ISSUES跟踪，本轮不改阈值或标绿。没有动默认包/启动器、用户数据契约或用户原README修改，没有push。
