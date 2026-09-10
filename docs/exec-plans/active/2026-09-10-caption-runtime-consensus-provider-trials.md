# 字幕运行时、片段仲裁、审核响应与 Provider 静态试稿

## Goal
落实本轮用户交接：P0 样式稳定单行、候选片段共识与人工优先、审核 Enter 即时切行；随后受控 Provider DesignSpec 静态试稿与持久偏好。

## Non-goals
不重跑完整 ASR，不改已通过的说话人映射/34 秒交接/快捷键窗口/时间轴 LOD；不覆盖正式主题或用户数据。无位图需求，不调用 image_gen。静态选定前不做复杂动画。最多一次构建，源码门未过不构建。

## Acceptance criteria
- [ ] 入口 HEAD/工作区/实际进程/包内 BuildIdentity 与 SourceSHA256 核实。
- [ ] 应用预设、暂停、首播放帧、cue 更新、seek 返回、重播、保存关闭重开全链样式记录；不可变解析样式及优先级统一。5 预设各 5 秒，长句单行，预览/导出相同 hash/行数。
- [ ] 图二真实文案片段对齐回归，人工 Current 不被刷新/保存重开/重新仲裁覆盖；UI 显示选择理由，候选/来源/时间/对齐/置信来源持久保留。
- [ ] 30 次真实 Enter 不丢/重复/错跳；前后 median/P95 与子阶段耗时；目标 <50/<100ms；昂贵工作异步或合并，单次不重建整表/时间轴/ASS。
- [ ] 实际 Provider/模型/能力/连接状态脱敏清单；统一输入/schema/长度；并发 <=2、90 秒总超时、超时最多一次重试、失败切换、本地降级。
- [ ] 三个不同静态方向、深内描边/浅外描边/渐变/软阴影；统一游戏全图和 1:1；浏览器安全区/单行/字体/溢出/Alpha/脚本门；稳定性和审美分开，第一名最多一次改进。
- [ ] 版本化偏好记录及新进程回读；未获用户选稿/评分不伪造正面样本。
- [ ] 定向测试、运行视觉、文档/ADR、分块提交；逐项披露未通过项。

## Current state
入口 2026-09-10 15:00 UTC（23:00 CST），HEAD 9793a83bc057fcd0cbd94fe4645cfb7b91bc25af；仅既存未跟踪 dist-prev-8f242df-prebuild/。提升后 CIM 未发现运行中 2ByteASR.exe，Qt 6.9.2 可用。旧报告不是本轮运行证据。

## Tasks
1. 身份、代码路径与 before 证据，P0 逐项修复验证。
2. Provider 规范化试稿/本地编译/排行榜/偏好存储，三份静态交付。
3. 源码通过后决定唯一构建并做包内审计；交付清单。

## Verification strategy
所有输出与隔离设置放 tmp/caption-runtime-trials/。Qt 文件分进程 offscreen；headed 用正常入口和原生 mpv 截图，浏览器测真实 DOM，导出另取生产渲染证据。短场景 <=8 秒且静音。P0 截止 16:30 UTC，P1 单独 <=75 分钟，总截止 18:00 UTC，限时即停并保留未通过项。

## Decisions
- 当前入口未运行 EXE：只能报告待核实用户实际测试版本；可独立启动已知包核对身份，不将新测试冒充用户进程。
- 用户最新要求优先于旧 skill 的图片必经门；纯文字/框体走本地确定性编译。

## Findings
- 独立冷启旧包 31/31：进程内 git=c082108、SourceSHA256=eaa7c40211a0762b63ecc9c3b090332736e16e6db3831e60552511c321d2ce2f，身份在 tmp/caption-runtime-trials/entry-exe/local/2ByteASR/logs/build_identity.json。入口时无用户进程，不能据此确认用户此前打开哪份包。
- RenderCueDTO.capture/to_dict 缺 base_preset_id/appearance_generation；后台 ASS 和自动保存因此丢预设身份。ASS 另仅将 resolved_style 用于位置，却以原 style_id 输出外观，且 WrapStyle=0。已补字段，原生生成逐 cue 的解析样式；冻结 derived style 的布局也纳入解析。
- 原仲裁不是整句 exact-match：已有本地替换，但受等长/整块相同/语气词门限制。图二第一块“哦他→这还/啊还”块不同，后续“他→还”被粒子门阻止。新字符证据保留首字争议，采纳两处主体共识，不引入新字符。
- 小工程 30 次 Enter baseline median=5.6362ms/P95=6.4787ms，after-r1=2.0906/3.0068ms，30/30正确。此基线未复现用户明显停顿，不冒称长工程/编辑提交路径已验收。
- before-r3 五预设 30 状态 glyph hash 各自一致，未复现原字体消失；缺字段由定向派生样式回归确认。before-r3 因审计未 setClean 在退出被保存弹窗挡住，外层150秒超时；截图有效，整体退出失败。after-r1 修正审计关闭纪律后正常exit0。
- 新契约7、既有review7、p67样式21、shadow2、p64 ASS/持久化2通过；tsc通过。p64整文件Qt退出崩溃（保留日志，未计为通过）。round19旧测试期待setInterval但实现已setTimeout，另旧Harness缺position_overlay，均保留未通过，不顺手重写旧夹具。

## Progress
- 15:00 UTC 开始，读交接、AGENTS、项目状态/活跃计划索引、Studio/recognition/验证相关文档；建立本计划承载所有验收门。
- 完成第一轮源运行短证据；继续补派生预设状态链、编辑 Enter 分阶段与生产导出，再进入 Provider 静态试稿。
- 实屏拦下after-final的VisualGraph三行（其初始passed仅键盘门，不是视觉通过）；改max-content/nowrap后after-visual-r2五预设各5.03秒、31状态含真实重开与Alpha高度通过。最终默认style hash=9fd11a81c33313a22a34ae7db8af21aa0c2bebb4bbf09cfe743fb812cf64e13c，生产3秒导出一致、1行。
- Web字体ready过早导致LIVE/Remotion字体不同，显式fonts.load后web-runtime-r2共21门通过；首轮六帧失败保留。
- 编辑Enter基线8.72/11.05ms但0/30前进；修正普通Enter路由后review-edit-r2=5.2088/6.8735ms、30/30，键内整表/ASS重建均0。非编辑确认after-r1=2.09/3.01ms。未增加下一视频帧预解码，不宣称完整满足该子项。
- 最终定向contract7/review7/export2与tsc通过。尚未做完整分阶段耗时统计、任意用户长工程/所有旧Web主题验证；保持范围真实。

## Blockers
- 无运行中的用户 EXE，实际用户测试版本暂不能确认。

## P1 milestone / provider evidence
- 最后复核HTTP日志更正计数：DeepSeek为1次应用级调用，但现有adapter在SSE→整段回退时实际发送2次设计HTTP（均200），另有1次readiness。严格“一次底层请求”门未通过；前文“每家1次”均指应用调用，不能当成wire请求数。未手动重发DeepSeek。本轮不再扩展传输修复。
- 开始15:48 UTC，设计阶段截止17:03 UTC。用户直接消息确认了DeepSeek api.deepseek.com/Agy/Grok/Codex CLI可接收P1要求、样文、同游戏帧与schema；此前两次自动审批拒绝未发请求。可选Agy交叉审稿又因派生候选图片载荷被拒，未再外发，改由本助手直接读图。
- common输入SHA256=5f8453760b772640998db614bca1df576c219866b320559d9c1ea5e9c555ddba，两个批次一致。但文字端点只收到同帧引用与说明，Agy明确无工具读图，所以“所有Provider相同像素输入”未通过，不能称多模态公平对比。
- 实际设计请求每家1次：Codex CLI默认模型（实际模型名未返回）20.422s/首token19.468s；Grok4.6 80.422s/73.016s；Agy gemini-3.8-flash-high 32.906s/30.422s；DeepSeekV4 Pro41.625s/首token未记录。均返回合法JSON/schema。Agy另有一次0.015s本地载荷预检失败，未发出请求。
- 首轮验证器将“最暗渐变停点”混入schema。已分离schema与审美检查；Grok从原流日志恢复，不重发。DeepSeek HTTP原始正文未保留，不能渲染、编译或评分；新工具现先保存原始正文再校验。此缺口保留，不用后续他稿补作DeepSeek成功。
- 三原稿全为pressed_ticket，仅原排名第一Grok做一次集中改进为开放托底；Codex/Agy仍属票根家族，多样性部分不足。最终三稿各11个布尔浏览器门通过：单行/唯一语义/字体/描边/安全区/透明度/脚本等；数值审美来自本助手读图且用户评分为空。
- 新正常Studio静态入口为一份已选Provider DesignSpec+两个明确标注的本地对照，不跨Provider静默请求；失败仍有本地三稿。所有概念/代码单请求预算封顶90秒。偏好JSON有5条负面规则、3个pending候选、0个用户选择；新进程自检8门通过，未把助手评分作为用户正样本。
- 第一名隔离Studio14门（应用、拖动、短播放/seek、保存重开）通过；3秒生产Web导出LIVE/编码bbox=[144,201,815,277]完全一致，1,361,650 bytes。其它两稿只完成浏览器静态验收。旧主题面板长句暴露窄文字井适配回归，测量改取真实父容器宽度后该文件3/3通过，shared Web/Remotion21门再通过。

## Final evidence checklist（交付用；尚有未通过项）

1. **覆盖转换与hash**：RenderCueDTO缺base_preset_id/appearance_generation，后台ASS/自动保存从主预设退到派生默认。采用原9793a83 DTO和同一夹具、以新hash算法重构：暂停2574e2d75be6be604c3c78bc3279cf4ea3b3ca97caafea41f475788ea3334568 → 旧worker0589915cfed1b64d5df8932e3d9505ae1ee08987f8cbbce14ef28dc8f7b4f5f3；新worker恢复2574e2d…4568。旧worker为Microsoft YaHei UI/52，新worker为Source Han Sans SC Heavy/139.34375（显示前fit）。这是[基线DTO重构](../../../tmp/caption-runtime-trials/style-transition-reconstruction.json)，不是原用户工程实录。普通预设基线未复现字体消失；另实际抓到并修正VisualGraph三行和Web导出font-ready竞态。
2. **状态截图**：[暂停](../../../tmp/caption-runtime-trials/after-visual-r2/0-game-paused.png)、[首播放帧](../../../tmp/caption-runtime-trials/after-visual-r2/0-game-first.png)、[1秒](../../../tmp/caption-runtime-trials/after-visual-r2/0-game-1s.png)、[3秒](../../../tmp/caption-runtime-trials/after-visual-r2/0-game-3s.png)、[seek](../../../tmp/caption-runtime-trials/after-visual-r2/0-game-seek.png)、[重播](../../../tmp/caption-runtime-trials/after-visual-r2/0-game-replay.png)、[真实重开](../../../tmp/caption-runtime-trials/after-visual-r2/reopened-studio.png)、[生产导出](../../../tmp/caption-runtime-trials/production-export/export-1.png)。五预设各5.03秒静音、31状态。最终默认hash=9fd11a81c33313a22a34ae7db8af21aa0c2bebb4bbf09cfe743fb812cf64e13c与生产导出一致、1行。不能用这些夹具宣称所有用户工程已验收。
3. **图二1/2/3/4**：原局部算法第一替换块“哦他→这还/啊还”不一致，后一个“他→还”又被粒子保护门挡住；不是纯exact-match。新对齐保留哦/这/啊争议，默认选择“哦还有送球的还有送球的”。Current若已人工修改/选中，manual_caption_text最高优先；Undo/Redo、模型刷新、保存重开/再次仲裁保持Current。独立文本证据不被标成声学概率，不接受无支持润色；候选/对齐/来源/时间/理由进入保存记录。
4. **Enter前后**：普通确认5.636/6.479→2.091/3.007ms；编辑器Enter原8.723/11.053ms但0/30前进，新5.209/6.874ms且30/30正确、按键内0整表/ASS重建。计时口径是keydown到选择提交/返回，不是最终视频帧抵达。完整八阶段耗时、下一条视频帧额外预取未完成；文本更改后的后台ASS仍使用现有debounce/actor，不宣称已经实现整轨增量编译。
5. **Provider清单**：DeepSeek V4 Pro、Agy gemini-3.8-flash-high、Grok4.6和Codex默认CLI均真实返回；另自定义gpt-5.6-sol/Gemini gemini-3.7-flash-high配置存在但未检测到凭据、未请求。全部本轮只证明文本/结构化输出，图像生成没有验证或使用，视觉能力不得从注册表声明冒充实测。
6. **稳定性/审美**：见[独立排行榜](../../../examples/web-themes/provider-static-20260911/provider-results.json)和[可读表](../../../examples/web-themes/provider-static-20260911/README.md)。实际请求返回/JSON/schema均1/1；DeepSeek缺原稿，HTML/浏览器/审美N/A。三稿数值是本助手对本稿的主观评价，不是用户评分或长期排名。缺失首token保持null，不写0。
7. **三份全图与1:1**：[最终静态候选](../../../examples/web-themes/provider-static-20260911/README.md)。保留原始DesignSpec、唯一改进记录、全图/1:1/透明图/HTML/可导入主题；没有自动选择或覆盖正式主题，没有复杂动画。
8. **image_gen**：无需调用，实际调用0、图片404路由0。
9. **偏好持久化**：[版本化记录](../../design/caption-preferences.json)；[新进程8门回读](../../../tmp/caption-runtime-trials/source-selftest/result.json)。3个pending试稿/0用户选择，正例为空；测试另证实接受且评分>=8才入最近最多两项参考，拒绝稿不入。没有训练/自动学习声明。
10. **未通过**：原用户EXE进程身份不可回溯；原工程字体问题无现场复现；P0完整阶段性能/视频预取/ASS增量尚缺；全局多组重叠显示未新增完整矩阵；三个方向多样性部分不足；Provider一致像素输入未过、Agy视觉没实证、DeepSeek原稿丢失；两稿未做Studio/视频导出；旧p64整文件Qt退出和round19旧fixture失败保留。源码验证不能代替最终包或真人认可。计划保持active，不移到completed。

## 唯一构建（16:52–16:56 UTC）
- P0提交2542b74；P1提交0c71324。独立构建192.9秒，无第二次构建、未覆盖旧包。入口旧dist-prev未跟踪目录始终保留；metadata git_dirty=true来自该既存目录，产品源文件在构建时已提交。
- EXE：dist/caption-runtime-20260911/2ByteASR/2ByteASR.exe，12,209,059 bytes，SHA256=57a312aced2bff2b1f9c7d8f89802d25f4457faf0ced74da7f9105dd44c2d800。
- 进程内git=0c71324df57bab0bece7419578a5648e69c8609e，SourceSHA256=a06fb479b4098d21c60a71c10e442f8196fc18d3ef9a3cc7e2c0eb0a62a868e0。519输入/507原文件/264归档模块/1构建spec差异0；离线自检8门通过、外部请求0、偏好3pending/0用户选择。[Build Truth](../../../tmp/caption-runtime-trials/build-truth.json)、[包内回读](../../../tmp/caption-runtime-trials/frozen-selftest/result.json)。
- 包内真实短场景完成：frozen-runtime正常exit0，五预设各5.03–5.05秒静音、31状态含真实重开均单行；普通确认30/30、median2.1923/P952.9520ms。frozen-review-edit真实编辑Enter30/30、median5.29575/P956.7653ms，按键内整表/ASS重建各0；默认静音。实屏已读，不以json标记代替看图。[包内状态证据](../../../tmp/caption-runtime-trials/frozen-runtime/result.json)、[包内编辑Enter](../../../tmp/caption-runtime-trials/frozen-review-edit/result.json)。
- 三份静态候选另随包复制到examples/web-themes/provider-static-20260911（34个审阅文件），不是第二次构建；EXE及源码指纹未改。
- 17:04 UTC验收收口：实现工作未再扩展，全部未通过项保持开放；P1实现/设计在16:52前完成，之后仅构建/包内检查/报告。没有全量ASR或长播放，正式构建1次。真人审美/真实工程反馈待用户，不将本计划移动为completed。
