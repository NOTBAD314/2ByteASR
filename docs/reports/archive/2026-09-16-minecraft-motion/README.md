# Minecraft 同题生成与 MotionSpec 取证

本档保存2026-09-16这一轮的历史证据，当前状态以PROJECT_STATE和活动计划为准。上轮r5的CRT视觉通过结论已被用户否定，不作为本轮合格样本。所有评分均为Astra判断，无真人认可。

## 8aa7 原始链路

请求 `8aa7c98cd3b74918ad9b37d3fe2538ea` 原始brief为“Minecraft像素风格”。原prompt SHA256 `244ac5611d6e8f8312f001cb841dcf99381c0315f243902634edf8d2962ff2a2`；原响应SHA256 `dab93854818ed349b1db67ec0b24f8e9819ecd7898112c40917dacc6d1b4f455`。原件只读，副本及逐文件SHA在仓库 `tmp/minecraft-motion-20260916/original` 与 `original-manifest.json`。

原有效prompt没有整段纸/金属/CRT测试brief混入，但含纸角、币缘、CRT等通用构图例子与固定bottom/94%布局示例。原始A/B/C已经是稀疏色块、红线和紫色文字。B的cueHtml、cueCss、stageHtml、stageCss、motionSpec在provider原文→ledger→compiled三阶段逐字段完全相同；没有由宿主替换主题或删除节点/动作的证据。原参考截图是另一款游戏实况画面，不是Minecraft场景，本轮明确只作为叠加背景。原卡片1500ms取帧不在入场前，但固定320×180和宽装饰边界使主体很小。详见 `brief-chain.json`。

500ms cue中，原B的build opacity窗口为[0,.06]秒，breathe为[.29500000000000004,.42500000000000004]，resolve为[.425,.46249999999999997]。相邻边界差5.551115123125783e-17秒，被旧JS严格比较误判重叠。实际目标为DOM索引3的DIV.redstone-text，进入失败前timelineCount=0；不是旧mount残留、编译器添加动画或作者真实重叠。原B五条track全部保留。修复采用整数微秒的半开区间，Python与JS对实际匹配节点/属性使用同一规则，repeat在原窗口内分段。真实重叠仍拒绝并指出双方track、节点和窗口；不覆写、不删track、不强制opacity、不静态兜底。

实际Chromium原稿50/100/101/300/500/1500/3000/6000ms全部通过。`replay-after/result.json`保留27项时间转换、实际selector别名、三实例隔离、随机/倒退seek、重复mount、失败清理和新实例重试；`replay-before`保留原错误。这些是运行正确性证据，不是视觉合格证据。

## 本轮真实调用

|调用|服务/模型|耗时|已返回tokens|结果|
|---|---|---:|---:|---|
|生成1|DeepSeek / deepseek-v4-pro|127.938s|21752|14k输出上限截断；部分原文保留，不作为完整三稿|
|生成2|OpenAI / gpt-4.1-mini|56.297s|15590|三稿技术契约失败，未评分|
|修复1|OpenAI / gpt-4.1-mini|6.078s|3126|仍未形成合法完整候选|
|生成3|Antigravity CLI / gemini-3.8-flash-high|251.813s|22839（从原stream追溯）|模型请求工具，CLI权限策略拒绝，无设计正文；未扩权|
|生成4|DeepSeek / deepseek-v4-pro|100.422s|19013|原稿遭两项误判；规则纠正后离线可运行，视觉全部拒绝|
|修复2|DeepSeek / deepseek-v4-pro|2.437s|4286|未修复误判；随后修宿主规则，没有篡改模型原稿|
|生成5|OpenAI / gpt-6-astra|146.453s|未知|等待非流式完整响应时远端断开，无返回正文；不评视觉|
|生成6（r1 EXE）|OpenAI / gpt-6-astra|335.250s|未知|正文38128字符、SSE共15845事件触及4MiB协议限额；完整生成失败，A/B原始完整候选仍保留|
|修复3（正常UI继续草稿）|OpenAI / gpt-6-astra|116.312s|11949|只补C的cueHtml/cueCss/motionSpec；C错误理解单位，需后续本地定点纠正|

另有OpenAI本地输入预算拒绝和agy本地RE2 schema拒绝，两者有发送前失败证据，保留原attempt并标dispatched=false，不占真实模型6次额度。所有费用未知，未返回usage的失败不按0收费计算。Gemini usage追溯包含input22372/output467/thinking399，total22839，thinking是细分不重复相加。全部请求身份及原始usage见 `tmp/minecraft-motion-20260916/call-budget.json`，Gemini追溯单独存档。

输入以同一Minecraft三方向brief为基线，第二次DeepSeek及Astra追加已观察到的具体问题；不是盲目重复或完全相同prompt的统计基准。正式比较对象均使用相同中文“这次终于找到出口了”、6秒cue、共享渲染器；前几次输入参考为同一真实游戏截图，第6次外发该图被自动审批拒绝，安全替代为程序绘制的虚构场景。最终真实游戏静帧合成完全本地完成。输入参考差异和样本量很小，不宣称严格控制实验、全市场或普遍最优。

生成6应用请求158a3645fbad406cb11a5032ffdac065，远端resp_05b16fd83f3a9e41006aaa529b1d5087d0b6b5b8d790554999。同ID只读GET返回404，无重新生成。补字段远端resp_0fc9f14e199fb2d6006aaa5687dd1887d083d05d412c5adc47，input4773/output7176，reasoning433为细分，不另加。返回用量总计98555 tokens（包括Gemini追溯）；生成5/6无usage不按零费用。真实完整生成6/6、修复3/6，所有模型费用未知。本地C单位事务model_calls=0、cost=0。

## 保留作品与实际闭环

Astra已查看A/B/C每个方向的全部144帧、无字图和实际游戏静帧合成。A的草顶、土侧、石阶和木牌支持具有明确体积，分步组装/尘屑/拆解；B的红石火把、转折路径、错时节点与活塞先后触发标牌，再断电收回。A/B接受为可用方向，B正文更清晰。C原修复按1px使用12px宿主单位而全空，该版本明确拒绝；派生事务只将cueCss的单位绑定到100vh/1080，保留所有几何比例、字体、配色、HTML和动作，得到可辨认立体黑曜石门与珍珠，保持空间流动较克制。C轮廓和构图与A/B明显不同，但不夸大为持续复杂粒子系统。真实游戏背景是另一游戏的战斗实况静帧；B/C右侧可能覆盖主播形象，应按素材调整放置。

源码UI恢复387332fc59254480a37eb085aeb59cba选B，完整动画播放和正常重试主题代码建立新实例/操作，源码哈希不变；应用、主题库/工程保存、新进程重开成功。实际1920×1080 H264六秒180帧165703字节，输出tmp/minecraft-motion-20260916/recovered-ui-02/new-generation-export.mp4（历史审计文件名；本次是恢复，不是新生成）。用户配置哈希未变。最终r2 EXE尚待构建，真实新生成预算耗尽，不能以此恢复替代该验收条件。

## 拒绝依据

DeepSeek第二次的A是浮着的文字/招牌与平面棋盘块，缺少可信搭建小场景；B机关散在角落，路径和主体没有装配关系；C纹理使用错误定位参照，紫色棋盘铺满画布，黑曜石结构弱。实际PNG在 `deepseek-02-preview`；全部实际查看后拒绝，未应用或保存。仅看静态已可判断的严重构图缺陷，没有把这些图宣称为“连续动画已通过”。第一次DeepSeek的部分B还含禁止的inline style，宿主安全净化会改变布局，因此不能当作正常生成技术通过。

## 改动与边界

适配补充：最初三稿的长句自动检查均显示通过，Astra实际看图发现A溢出木牌、B上下裁切，故撤销“长句已完整”的结论。共享排版改为检测作者定高文本区域，仅对实际超高的显示文字拟合，不改主题源码/动作；A/B36字完整三行，C保持原字号。17项实际字体/换行/LIVE与Remotion像素回归通过；最终包升级为r3。此前源码B的六秒样句闭环证据仍有效，不能将其扩大为当时所有长句正确。

- source-5将明确主题与截图背景分开，移除无关风格例子，先做6秒正常作品再适配短cue；不加入固定Minecraft模板。
- 完整方向预览为共享runtime实际24fps/144帧MP4，窗口显示全画幅12fps循环；静态细节放大明确标识。完整重做消耗generation额度，精确修复冻结无关布局配色。
- 修正可选design_spec.theme误拒，仅允许固定back.out(1.7)回弹；安全HTML/CSS和数值/属性约束保持。
- Responses按[官方事件协议](https://developers.openai.com/api/reference/typescript/resources/beta/subresources/responses/methods/create)流式接收，必须完整终态且与逐段正文一致；失败不自动再发付费请求。CLI工具拒绝立即终止并保留失败。

相关回归：47项MotionSpec/修复单测和27项真实浏览器检查；23项创作/UI、28项预算/身份/应用、12项真实字幕像素；后续47项协议/CLI/schema/运动、27项流式/身份/预算/重链接、62项轨道/删除/音频/词库。各组可能重叠，不合并冒充独立测试总数，未重跑全库。历史严格播放/冷启门保留原状态。
