# 2026-10-06 完成页摘要、词库链路与游戏校对

## Goal
按本轮完整用户要求，核对最新 job 538e88c9bf7c4471ae55b3807103f3f0，修复完成页默认摘要与纵向分配、普通词库保存启用链、统一内容场景及校对召回/应用，核实同条件性能。

## Non-goals
不改用户数据契约，不触碰 reports/、真实工程、个人配置或词库；不做社区/更新器/主题重构，不擅自覆盖 CHICHOO 或改名。保留身份隔离、自然交接、固定布局、人工编辑与目标码率修订。

## Acceptance criteria
1. 默认任务摘要2–4行、日志摘要4–6行取实际本轮数据；摘要/详情/收起明确。普通/最大/窄窗/高DPI完整窗口证据，底部正常边距及三列对齐。
2. 逐层核对编辑→提交→数据库→启用→新快照→索引→候选→最终结果。明确两目标真实库缺项或丢失环节，正常UI可见关联预览/确认/诊断；不注入生产替换。
3. 统一带来源的内容场景传到实际请求；精确别名与模糊纠错分开，普通动画语境保护。本地已确认映射独立于网络并保持canonical大小写及原发音span。
4. 多路、分位置候选与实体角色进入版本化紧凑生产提示词；疑似词有明确处理结果。保护器核实际ASR支持，普通改写仍拦截。
5. 当前词库重新校对读取已提交新快照，复用证据，差异预览/版本检查/undo保护人工修改。
6. 定向真实云端对照与有限正常入口端到端；记录次数、功能、冷/热/cache、请求数/queue/阶段/质量。失败/降级不能当提速。
7. 相关回归、源码与冻结包Build Truth及明确启动入口、脱敏实际prompt、完整截图和数据保护证据，文档更新后逐项签收。

## Current state
已读取完整粘贴请求、两份交付说明及当前状态导航。当前文档显示根入口已整合到 recognition-correctness 候选；需要实际构建核对。大量既有dirty工作必须保留。最新任务299.112s、三本地模型/云端校对/5批断句均需读取本轮原始诊断复核，不能继承旧配置拒绝结论。

## Tasks
- Root：最新日志/构建/数据路径取证、性能与调度、回归、正常GUI/构建验收与文档整合。
- Completion：摘要模型与响应高度布局、真实完成页视觉验收驱动。
- Glossary：普通保存/启用/草稿提交/快照及诊断入口、可见关联预览。
- Correction：统一场景、多路候选、生产prompt/protocol与实际证据保护。

## Verification strategy
测试输出均在 tmp/completion-glossary-context-20261006；导入前显式设置 startup trace与test root。真实用户资料只读定点SHA保全，普通操作使用独立副本，通过正常窗口入口。GUI与构建由Root串行；Qt逐文件offscreen。先使用本轮保留中间结果，之后有限真实完整运行，网络审批不绕过。

## Findings
- 最新 PROJECT_STATE 已明确两候选日常整合；路径差异本身不能证明旧版。
- 前轮两目标成功依赖隔离正常UI新增映射；不构成日常个人库已有映射的证明。
- 词库只读复核：真实 learned_game_terms.json SHA F6B6CE1E…A9CE3，瓦罗兰特 revision51/162条mapping；只有 CHICHOO→CHICHOO（选手ID/用户确认），没有球球、奥特曼、CHIOCHOO、autumn。不能从旧隔离成功或revision数字推断缓存坏；此前用户操作在哪一步未入库仍无历史提交证据。
- 普通显式添加/编辑已经读取当前QLineEdit值、保存from=别名/to=规范词和确认字段并增加revision；现有缺口是未提交输入被导航/任务冻结忽略，及“试一下”只预览浏览库、不能说明本批启用。新增可见草稿Save/Discard/Cancel、保存归属词库锁定、通用关联预览确认与真实批次/浏览预览分开诊断；未偷偷改真实个人库。

## Decisions
- 新要求覆盖旧默认折叠要求。
- 子任务按文件边界分工，ui.py由Completion持有，其它集成点由Root协调。
- 先保全当前字节与精确增量，禁止add-all继承dirty工作。

## Blockers
- 实际对照首次执行被自动审批拒绝，CreateProcess未发生、云端请求0；理由为非公开ASR正文/词库外发缺少明确载荷及Grok接收方授权。用户现已明确回复“授权上述有界验证”：最多10次已选Grok4.7请求（旧/新8+正常Home2），仅文字/已启用词库，不发送原视频或更换服务。
- 初始10次应用请求已耗尽，用户已另授权正常Studio同素材追加最多2次。r3新审计守卫忽略有效typed ProviderSnapshot、重复解析扁平兼容字段，provider submit之前误报“ASR requires an explicitly selected CLI provider profile”，实测 provider_submissions=[] / actual_cli_model_calls=[]，新增发送0、额度仍2。先窄修审计守卫、定向回归并重新整包r4，不动生产resolver或补丁覆盖r3。历史completion重启后无原RunOptions，现有重试入口不显示；同素材普通Home再Start不能完全复用FireRed/Qwen，不能把它称为零ASR。

## Progress
- 2026-10-06：完整要求读取、当前状态导航与职责划分完成；开始最新任务只读取证。
- 词库里程碑：7项新草稿/归属/保存失败/编辑/关联冲突/精准诊断/普通话题本地预览通过；原canonical UI+storage13项与Studio preview10项通过。初次sandbox pytest自有temp目录WinError5未运行用例，隔离目录下正常审批重跑通过。正常入口两进程UI验收driver已就绪，headed与真实新ASR/最终Studio链交由Root执行，当前测试不替代正常全流程证据。
- 正常入口里程碑：glossary-source-r2 两进程保存/启用/恢复通过，revision57、89有效词、两目标及第三自定义名字进入实际快照；真实个人库SHA保持。未做新ASR，不能因此声称最终识别已包含目标。completion-source-natural-r2 经正常quick_start回放本轮50cue终态、默认/详情/收起/最大/窄窗/三语整窗通过，实际provider0。自然DPI最大化摘要间距正常；极端4K逻辑高度不通过拉长行间距填满，字体行距有界，超出真实4/6行容量的空间显式记录为限制。
- 生产逻辑里程碑：67项场景/召回/保护器/字映射相关回归通过；Root6项完整短素材ID/说话人打包、实际Qwen发送上下文及未知置信度回归通过。泛用packer的32字/行结构成本已正确计入短素材预算，否则50行会意外拆成两批。实际云端和有限Home运行待执行；本地prompt规划12,190字符不能当实际CLI线长实测。
- 配置修订后glossary-source-r4 正常保存/启用/两进程重启通过，隔离config保留用户当前Grok4.7与三本地模型。早期r2/r3仅词库链成功，driver把实际settings副本放在local路径而非隔离config，实际默认服务不是当前选择；不拿这些证明配置完整。156项指定回归通过，cue_boundary_ownership两fixture缺cue_controller在精确HEAD复现，记录为既存失败。Root group/provider/cache36项通过。第三人工样本驱动早期等待未开Studio、旧QLineEdit假设、紧凑工具栏隐藏按钮失败保留；按真实入口菜单修订后重跑。
- 源码实际Studio里程碑：glossary-apply-source-r5通过，第三人工样本经可见更多菜单、勾选差异、正常应用、CtrlZ/Y、保存、四格式导出，provider0、原副本词库及保全工程SHA保持。r4发现真实产品问题：差异列表自身select_cue导航递增revision使预览误判过期。修复只在先前有效、仅select_cue事务且完整可编辑文档不变时重绑；25项定向正反测试及实际GUI通过，人工位置/关键帧/时间等仍拒绝旧预览。默认完成页自然DPI与受控1.5源码两组整窗通过。
- 最终源码协议v12 / content-scene-v2-clause-topic；正常保存r4rev57的50条保留素材规划11,807字符、0.938s冷/0.238s暖、28候选/11疑似。语义矛盾、无对应替换或空依据的疑似词回执保持待审；本地CHIOCHOO不会被已有CHICHOO+两ASR票改回。组合firered_primary缓存398词实际上MOSS派生，已明确拒绝充当独立FireRed词钟；对照两分支均明示缺独立raw词表，不伪造。开始build-r1完整冻结候选，实际云端与新Home仍等待外发授权。
- 授权后里程碑：build-r1在冻结指纹校验处停止（未进入PyInstaller），保留所有证据并只读定位差异；Home审计增加两请求硬上限，后续请求拒绝时必须记为失败，不能删功能算成功。将使用新build-r2，禁止补丁覆盖r1负载。
- 定向云端里程碑：授权r2旧/新一对实际完成，source_unchanged=true、private OAuth已移除，8次应用请求，无ASR／联网／缓存。相同UI-r4 rev57快照／保留50记录，旧6次189.111s（校对61.661／断句127.391）、新2次164.851s（校对101.337／断句63.449），总减24.261s／12.83%；新校对更慢，不能宣称普遍提速。两分支50/50校对无fallback、所有AI断句正文／边界通过；最终51与49cue属分段差异，不是正文丢失。新11疑似处理完整（2replace/5keep/3review/1missing），2建议被保护器拒绝、AI采纳0；不能据此宣称准确率提升。真实校对消息内容22133→11828字符，与规划值分开。原299任务快照不同，不纳入公平一对。
- 冻结r1根因已复算：仅审计实际wire版本检查在metadata→copy之间late修改，1060库存相同，stage逐文件匹配manifest；不是日常版本／混合DLL问题。固定源码后build-r2已通过冻结门，Source2a3cda96143e2f6c42f1221934d7e432127e92d2d7a22e6a46ec631f3d4aa6b3／1060，开始完整PyInstaller；后续仍需包内Build Truth、冻结整窗和一次正常Home三模型／Studio／导出。
- 冻结r2完成：EXE7ed6c54c…24ff；运行前后BuildTruth均1060源/1043raw/555compiled/7inputs/8assets errors0。普通/最大/详情/主动收起/窄窗/三语的自然DPI与受控1.5两组18整窗通过，10图人工视觉复核；normalUI词库保存启用重启及第三人工样本正常差异勾选/undo/四格式通过。英文/日文只证明布局，部分诊断文案中文；窄窗顶栏品牌文字裁切是保留限制。
- 真实正常Home be35a8be16774f9ab449ac7cfb955b36：三本地模型完成、cache hits=[]、文件277.693s，实际原50处理记录→57保存cue，本地6处名字规范化；完成卡→同一exactref→Studio及四格式正确。首次Grok成功终态且checked_ids与50输入ID一致（完整body不可恢复、后续编辑保护未执行），但可选new_suspects cue29原“反手还能再推叶林”长度8，模型给[7,9)越界；旧接收器错误地整批JSON repair，第二次剩余17.671s超时，校对120.306s/50fallback。第3次断句请求在提交前被2次硬预算拒绝，local fallback3.407s，不算AI成功或同质量提速。
- 原Home压制选项键盘驱动错误（disabled标题使Down(index)不等于模型行号）保留失败证据，改审计真实popup item点击。另用严格显式partial delivery-only入口，对同一真实工程在r2完整EXE正常打开/四格式/13s视频/保存copy/布局回归117项通过、两1920×1080压制帧人工复核CHIOCHOO/autumn；源报告/工程/媒体SHA保持、provider0。原失败云端质量未伪装通过。整包17338原文件逐SHA保持，49新增均运行期__pycache__/*.pyc，非payload改写；全树严格相等=false据实保留。
- 正在窄修可选新增疑似词接收：坏跨度/坏类型/未知ID保留原row和validation_errors、待审元数据；mandatory覆盖/正文/编辑继续严格。已有50定向回归通过。后续整包r3重新构建，不对r2模块补丁覆盖；性能公平对照明确仍属于修订前v12。
- v13接收器里程碑：52项定向回归通过，包含真实[7,9)坏span与[6,8)正确span、50覆盖/有效邻句编辑、optional类型/未知ID全局review/summary/cache保全、mandatory坏结构在legacy/structured两路径仍失败。exact before/after/patch与prod SHA封存于correction-v13-before-after-ledger.json。未发新云端请求，准备正常Studio当前词库AI复核57最终cue/50原ASR证据；0建议仅dialog回执、不人为注入可保存差异。
- v13消费方窄修：Studio预览与失败校对重试的receipt显式保留无法归属的flat optional rows、原row/errors、批/source/输入记录来源；无法恢复的merged batch编号明确None，待审状态单列。39项相关回归通过，其中与前组有重复，不累加成独立用例总数。25个provider/cache回归另通过。未改正文应用、0建议保存或UI；新普通Studio验收使用真实config稳定路径，防止仅复制local文件却启动默认服务。新增外发仍0。
- r3完整构建启动：Source a359e87c79ab15791f71c7bf2c7347a83c27f65ff4fe9c75c8b361e6143ca0a4／1062、15611构建文件；git14834d00／dirty=true，build_time2026-10-06T05:50:58Z。本轮6个自有路径里程碑提交14834d00，继承dirty代码保留精确delta和全量冻结源。所有agent源码已锁定，冻结复制门通过，进入PyInstaller，不做r2模块覆盖。
- r3完整冻结已生成并移至明确新入口 `releases/local-completion-glossary-context-20261006/2ByteASR-r3/2ByteASR.exe`，EXE4ff8b8c3…71f47；运行前Build Truth1045raw/556compiled/7inputs/8assets errors0。两组自然/受控1.5 completion整窗各9张通过、provider0；错误的提前启动因前置整树SHA未完成被路径检查阻止，保留启动失败记录，未启动GUI/云端。
- r3正常词库首轮误把只读取证回执当数据库/配置输入，隔离检查在stable library解析处失败，真实原件保持、无模型请求。改用指定实际库/设置只读复制的fresh `glossary-frozen-r3-r2` 后正常保存/启用/关闭/第二进程重开通过，原库与设置SHA保持。失败证据未删。
- 用户已明确回复“授权追加最多2次”：同一67.653秒素材57当前cue/50原ASR文字参考/rev57候选，通过正常Studio复核，仍为Grok官方CLI/grok-4.7，不发送视频、不新ASR；repair/retry计入上限，CLI内部计费/网络重试不可观测。开始新 `recheck-frozen-r3-r1`，原Home失败状态不改。
- r3 Studio正常复核失败据实保留：UI provider正确grok_oauth/grok_account/grok-4.7，但请求2次本地尝试均在显式CLI profile校验处停止，实际provider/CLI调用均0；57cue全部fallback，不能写成云端成功或验证v13已解决实际模型响应。将修复真实当前词库复核的配置传递后再验，无须再次申请尚未使用的2次授权。
- 进一步定位上述零发送为验收守卫误判：`LiveGuard.submit`对已有typed `_asr_provider_snapshot`重复resolve，而生产AIClient已经收到有效snapshot.execution_settings，endpoint/transport/identity均支持typed marker。仅审计先尊重typed marker后保留原严格身份/预算检查，不改生产resolver/Studio/提示词。r3显式partial delivery-only正常工程/ref/四格式/13秒真实MP4/人工位置与保存117项通过，provider0、原媒体报告工程保持；原Home失败仍保留。
- 审计窄修冻结：typed marker优先，provider/model/transport/endpoint/profile_id/revision/fingerprint逐项仍检查，第三提交发送前拒绝；异步完成后0.2s event-loop等待再截真实结果。14项离线回归通过，四个v13生产文件与r3封存逐SHA保持，exact delta/ledger保全。r3整个17340文件在迁移与所有运行后逐SHA完全相同、删改新增0，9个指定原用户文件保持。完整r4将仅纳入审计身份/截图等待修订，不将该问题冒称产品配置缺陷。
