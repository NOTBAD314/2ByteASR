# 2026-10-06 真实识别身份、时间边界、词库与性能

## Goal
针对用户job `adbfdeb6a8d8472e8cf392014aac99b0` 建立完整输入→任务→结果→工程→Studio关联；修复同名新任务误开旧工程、假重叠与链式上爬、已确认词库断链以及实际无效等待。

## Non-goals
用户最新指示取消本轮社区词库/更新器扩展；前轮已验证开关和数据保护保留，未验扩展保全到tmp不接入。无无关UI重构，不覆盖旧工程/原视频/词库/设置/模型，不远端发布；按最新请求执行少量真实同配置端到端验证，输出与登录临时状态均隔离。

## Acceptance criteria
1. 同名/同path换内容/重复识别均有明确media/job/project身份和独立结果引用；重复完成幂等；取消/旧回调/人工更新/切工程防串写；旧原件SHA保持。
2. 15–21、22–28秒的边界过程与来源可审计；阅读尾部不制造声学重叠，真实插话保留；半开帧边界统一。
3. 自动位置由固定基础和区间计算，链式重叠复用有限槽；播放/seek/暂停重绘/缩放一致，手动布局和关键帧优先；旧工程不静默重排。
4. 核对revision51与当前DB真实目标映射，忠实规范大小写与0；启用域内confirmed别名通用本地落实、独立于联网；词库变更缓存/时间锚点/Studio与导出一致；不硬编码球球/奥特曼。
5. 联网可选共享总预算含重试/queue/cleanup、关闭零调用；分组减少碎批保持ID/说话人约束；confidence unknown有明确语义；计时准确，不把mock性能当实测。
6. 相同媒体/方案/功能边界的真实对照与源码/包GUI证据；没有实际推理/平台/听感明确未验。相关测试、源码指纹与资料保护清单齐备。

## Current state
用户report已保全 `tmp/recognition-correctness-20261006/user-report.json`，总632.483s/audio67.653s/48cue/50records。已关联原视频、原缓存、冻结快照及旧工程：该工程job元数据虽更新，project_id与创建时间被沿用，视频/音频source_in均为10926ms。新Home结果建立独立完整媒体图，不继承该裁入点。

源码正常GUI r8为65项/12截图/OS退出0，覆盖旧48cue不静默改动、边界和排版预览/撤销、正常词库保存与两次独立完成页打开。真实cold-r2运行208.916s（文件报告178.3s），但Qwen入口发现导入错误，Grok4.7返回unknown_model：仅为降级诊断，不能算同质量速度改进。Qwen已修且104身份/媒体图相关回归通过；使用原文件名、正常GUI确认别名及全三模型的cold-r3正在执行，冻结包待验。

## Tasks
- Root：原件关联/假重叠边界/自动布局、主UI结果引用集成、真实GUI/构建验收。
- upgrade_data_safety：任务/媒体/工程身份、结果保存/索引/cache防串写。
- community_core：revision51与当前词库精准只读核对、local aliases/锚点/候选审计。
- safe_updater：domain总预算/受保护分组批量/计时与置信未知。

## Verification strategy
所有测试/模型/工程/日志/trace在tmp，PySide按文件offscreen。原始数据只读精准定位与SHA保全，测试用副本。GUI和build由Root串行，私有桌面；报告重放、新推理、cache命中、冷/热明确分列。

## Findings
- report output工程job_id匹配，但created_at比本job早：旧save确实沿用较早project_id/媒体/时间轴，新独立job项目不继承。
- revision51冻结digest与本次report完全一致；当前DB只读核对仍相同revision，无球球/奥特曼/autumn映射。原样库扫描50、0替换；仅在隔离副本明确增两alias后6次替换、source-span锚点保留，真实库SHA未变。
- 原媒体SHA46e273ed…1fca2；重新16k解码1082453样本/67.6533125s与原audio cache全bytes一致。AAC首packet PTS=-2.533333、skip samples121600@48k，无解码PTS gap，约70.186头部时长含预滚，不拉伸/补尾。
- 18.4/25两交接 MOSS 来源分开（18.25→18.38、25.09→25.11），FireRed ±80ms邻域窗口造成伪声学范围；邻近其它speaker refs也不能成为当前cue声学证据。按共用incoming cue帧边界可将9结束18450→18383、13结束25217→25117；不凭短阈值剪来源重叠。
- 原632.483s是实测；group batch耗时累加583.072不等于stage160.04，不能减法冒充优化实测；最新离线50段规划22→5请求、prompt20180→17916字符，仅协议与规划证据。
- 新Home默认时长取实际解码音频与已知video stream结束的较大值。真实只读副本persist replay得到67653ms、video/audio入点0与出点67653；原live2工程SHA不变。较长真实视频保留，未知video stream结束时保守保留container，不更改旧工程的用户裁切。
- MOSS解码与共享PCM均1082453样本；波形差异是mono downmix增益约1/√2和s16量化，zero-lag cosine .9999999952，扣除增益后mean/max误差7.63e-6/1.53e-5。没有2.533s偏移证据，不修改decoder补偿。

## Decisions
- 最新用户请求覆盖范围；尚未验的社区/更新UI不接入真实软件。
- 不因短重叠阈值剪真实插话；先追声学与显示边界。

## Blockers
- 当前所选grok-4.7被真实服务以unknown_model终态拒绝。同素材全功能运行仍执行本地三模型和已确认映射，但不能完成同质量云端前后对照。未切换模型冒充同条件结果。
- 自动审批拒绝了独立的当前Grok模型目录查询：理由为尚无使用现有登录凭据联系该外部目录的明确授权。已停止该查询并删除临时凭据；本轮保留其限制，不绕过审批。现有识别任务使用独立短期access副本、无refresh，finally删除；原auth/config SHA校验保持。

## Progress
- 2026-10-06：最新范围切换，四并行职责建立，报告/输入关联启动。
- 身份生产16项通过；词库/保真扩大185项通过；Root完成页+词库保存38项、交接布局36项、实际片段边界/数字/有效音频60项通过。UI像素与冻结包待验，不据测试提前声明UI完成。
- 当前身份/媒体图组合104项与timeline integration另8项通过；图摘要覆盖实际媒体/音轨/映射/持久编辑，运行时预览元数据不制造误拒。原始source参考与普通人工工程入口保留。
- 源码GUI r8实测：65项、12张PrintWindow窗口截图、provider_calls=0、blocked_external=0、原项目/媒体/配置/词库摘要保持；为原记录重放与真实控件事务，不是新推理/试听。检查副本新增confirmed映射6次落实并保持原昵称时间span。
- 真实cold-r2首次完整服务运行记录Qwen导入bug与Grok终态配置拒绝；导入已窄修，unknown_model本任务按snapshot锁住后续无效发送，跨模型/新预算不永久关闭。
- cold-r3：同原media SHA、原basename/title、本轮正常术语UI确认的两目标映射、全三模型、联网补充开、全新隔离cache；启动前生产冻结，结果/源码/冻结GUI和计时继续核对。
