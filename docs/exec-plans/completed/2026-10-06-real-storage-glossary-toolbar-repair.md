# 2026-10-06 真实存储、术语预览与 Studio 工具栏修复

## Goal
解决用户截图中的真实失效：历史缓存扫描全部 0 B、当前 48 cue 工程术语预览空白、Studio 时间轴工具栏拥挤回归。以实际入口与数据身份为验收对象。

## Non-goals
不重跑全套 ASR，不改变工程/识别数据契约，不重做 Studio，不动模型永久删除及既有交接/人工编辑/稳定堆叠；不推送或发布。不以小型新登记样本代替真实历史数据验收。

## Acceptance criteria
- [x] 明确运行 EXE/资源指纹、实际用户根、48 cue 工程与当前已保存个人词库身份。
- [x] 安全检查与自动期限分离，手动清理只阻止实际消费者/核心资产/未核实依赖；历史归属识别在 UI 可见并可批量确认；0 B 无确认，工具估算未知明确可执行。
- [x] 真实旧覆盖层、派生媒体、辅助预览、日志、应用专用 uv 缓存按具体原因形成可执行计划；用户确认集合实际删除并复查文件/磁盘/依赖。
- [x] 新盘点项目根开发产物；只保留当前实际程序、用户指定一个回退、用户数据与必要小型追溯资料；确认集合后实际清理，未经批准写尚未执行。
- [x] 当前 48 cue 的 original/local/AI/final diff 可追踪，缺失别名在当前窗口确认补齐真实词库；低置信合理建议可见且默认未选；正常预览/应用/撤销/保存重开/导出身份一致。
- [x] 另一组通用别名及反例验证；额外云调用先按用途/载荷/上限取得一次新授权。
- [x] Studio 相同逻辑尺寸/DPI/面板状态前后整窗与入口路径验证；明确样式/布局根因，分组及范围下一行恢复，窄窗有序处理。
- [x] 一个完整最终候选与启动器状态明确；测试、真实计划、确认清理、真实工程流程、视觉证据分开记录；状态/架构更新，验证后分块提交。

## Current state

授权范围已签收，唯一最终候选3eb60e…／746f2a…固定源码与整包运行后保持，实际清理／真48工程名称／正常五入口与窄窗均有证。真实uv4.81GiB未取得单独确认、未执行，其他边界见最终里程碑及交付说明；此前Current state中的截图和失败均作为历史原件保留。日常、87ba回退、r4及其他dirty实现保持。

## Tasks
1. 身份核对与新盘点、收集真实旧结构和本轮调用脱敏诊断。
2. 修复 storage 安全/策略/legacy/工具维护/UI 计划刷新。
3. 修复当前术语 snapshot、检索、分层预览和当场关联流程。
4. 审计并恢复工具栏样式作用域与组布局。
5. 形成真实明确集合，集中请求必要的数据写入/删除/额外云调用确认。
6. 定向验证、一个最终构建、实际确认范围验收与交付。

## Findings
- 只读代码初查：strict legacy 项在 UI 被并入保护；legacy adoption 按进程名阻止全部历史；打开任一 Studio 工程令 `app_busy` 全拒绝手动；0 B 清理按钮仍启用，完成后未刷新树；uv 当前仅 prune --ci。尚需真实结构验证。

## Decisions
- 并行代理分别负责 storage、glossary、toolbar；root 负责实际对象、新开发目录盘点/维护、确认与 GUI 串行验收。
- 初始真实数据只读；清理与真实个人词库补齐均按用户明确要求先展示具体集合/关联再一次确认。此前 Grok 两次授权已用完，不复用。
- 工作证据存 `tmp/real-repair-20261006/`，交付小型证据复制到唯一release/evidence；被替代自有完整构建按还原证明回收，不累积完整测试包。

## Blockers

无已授权工作阻塞。实际uv4.81GiB的独立确认仍待用户答复，本计划按尚未执行明确交付；不影响已批准两集合或唯一最终候选签收。三主题整窗Qt抓图、既有短片码率、两已登记解释器异常保留，不冒充修复。

## Progress
- 2026-10-06：完整用户请求已读，三路只读诊断启动；实施前建立本计划。
### 2026-10-06 真实证据及授权里程碑
- 用户确认 296 GB 对象为当前项目根，选择 87ba5389…存储候选作为一个回退。README位置确为此候选目录。
- 新开发盘点 tmp116929042919B（94 errors/3729 links skipped）、releases144508073178B、build1357943806B、dist1948010135B；逻辑范围，不冒充物理释放。
- 当前真实工程id5fea2eace1084b3fa8414dd97bb237e9，__d411保存48cue；真实job5165fdf…全部48 input_text精确匹配。speaker stableS01/displayS00等解释截图，原S01名不改。
- 当前真实瓦罗兰特r51缺两别名/规范目标；本轮17:36调用无returned_edits、keep缺confirmedalias与recall gaps被UI隐藏。来源/词库/原ASR未修改，local只读新链可见cue5/12/16/40/41缺失。
- 人类明确授权真库奥特曼→autumn、球球→CHIOCHOO及当前48名称应用/保存；独立CHICHOO保留。新增DeepSeek/deepseek-v4-pro最多2HTTP（含必要1修复），尚未使用。
- 已核35个精确旧冻结程序目录69361675067逻辑B（64.598GiB），留每个个人配置契约/当前日常/选定回退/active r4。人类确认后已启动实际逐叶删除，结果待收尾复查。
- 真缓存scan17941775881B，手动32721对象10204470263B；SQLite SHA/mtime保持、无scanerror。人类批准精确集合，尚未执行；uv独立确认尚待回复，不能沿用此批准。
- Toolbar before-r1 audit错误点击产品本来隐藏的studio_open_button，未验收完成；修audit用可见project_import_button后before-r2正常观察115门、provider0/exit0/原件保持，布局门false原样保留。旧算法丢stretch/垂直top/粗组，未发现completion全局污染。
- 真词库source-local-r1初始ready等待超时，checks0/exit1、云0；保留原失败并定向修audit初始入口，不加调用/改门取绿。完成后仍需新EXE正常流程与整窗验收。
### 2026-10-06 实际执行与正常窗口里程碑
- 35份旧程序载荷均实际删除，logical69361675067B；每个指定个人配置保留。独立核查35入口不存在及87ba/daily/r4 SHA保持。volume79001735168B仅并发整卷观察，不单归此批。
- 正常设置窗口 storage-real-approved-r2 11门/exit0/provider0，32720 exact approved文件实际删除10204468789B、失败/等待0；after扫描7737307092B。精确postcheck仅logs/processes-14392.jsonl1474B仍在，消费者状态核实保留。源GUI04截图存在未完成重绘（旧16.71GiB图），不能作为after视觉证据；新只读冻结窗口将验证绘制后的范围。
- 真48 source-local-r3正常入口53门/exit0/cloud0，现场确认库两条关联r51→r53，5处名字应用、singleundo/redo、保存重开、正文/derived words/native pixels及16个组合/分轨文件4格式生产parser通过。时间/说话人/原ASR证据保持，CHICHOO独立保留。
- source toolbar-r1因教学提示条42px显隐条件不同，组控件完全相同但panel状态不同，原失败保留。统一通过正常close隐藏提示条后before-r3观察117门、布局false原样，source-r2前5路径与主题恢复均过；实际1000x700窄窗allocated113px小于3行需求132px，最后display/refine组超出，正在按真实QWidget布局补修，不放宽门。
- 术语预览增量依赖更早未提交的相关Terms/worker/context层；先单独保全经87ba候选与当前总链验证的两文件前置实现（386+/17-），本轮差异另提交，其他dirty保持。
### 2026-10-06 安全边界与窄窗里程碑
- storage 7个定向文件98门通过；新增完整媒体保存证明只在完整资产 SHA、已保存工程正常重定位且所有强引用已迁走后允许手动警告清理，自动仍保护。保存副本单独不足以解除保护，源探测期间身份/消费者变化会重新保护。
- source-toolbar-r3 134门通过，五入口/三主题/窄窗132px/恢复宽窗48px、正常播放跳转及快捷键通过。窄窗 PrintWindow 图为空底色，保留原图并增加真实 QWidget.grab 原始像素验收，未以几何通过冒充窄窗视觉正确。
- H: 原 FLV 清理后通过正常 Home→Studio 原媒体播放、三次 seek、原时间域与两秒软件压制；15门/provider0，原素材身份保持。全长波形、时间戳及代理再生明确不在此次短样本范围。
- 两个新 Settings 验收驱动早期陷入模态重入，失败记录保留；驱动改为独立于生成器的模态观察/动作，增加原异常与15秒线程栈回执，不扩大超时或修改产品门。
- 正常只读实际设置 storage-after-source-r2 19门通过；原始整窗已查看，7.21GiB管理范围／1.20GiB活动保护／1.20GiB未知／4.81GiB官方工具范围／14.09GiB模型分列；实际DB、清理回执、配置、库与当前工程SHA/mtime保持。
- media-relink-source-r3真实暴露：强引用保护覆盖missing-source理由导致另存按钮禁用。产品明确区分另存资产资格与清理资格；15定向回归后source-r4正常全链45门通过，原53KB完整样本单独保存、copy-only仍保护、正常重定位/Save保留剪辑区间与2x速率、native700ms映射900ms、另行确认清理旧53484B、资产和工程保留，provider0。
- 只读after开发四根新盘点196292665903逻辑B／182.812GiB，local19:04:31–19:05:55，非原子范围并有tmp94errors/4599links skipped；BEFORE证据未覆盖。剩余真实恢复归档57.073GB含VM与materials、源码/依赖/工程素材保持，daily/87ba/r4 EXE SHA再核保持。
- toolbar-source-r5加强真实Paint与原图非平坦门，05warm整窗Qt仍平坦，但同一窗口实际bar/range原图1114/676颜色且Paint/updatesEnabled/exposed正常；不是已证产品主题空白。保留失败，继续核对抓图顺序，不能按保存PNG成功宣称整窗验收。
- untouched87ba before-r4使用相同Qt先/PrintWindow后顺序仍在05warm整窗抓图单色，旧新版共同取图限制而非新布局因果。新增过宽theme root non-flat门只对三个明确主题更正为诊断；默认五入口中的实际主题bar/range像素、其余默认入口整窗、窄窗/恢复整窗及所有原几何/交互门保持严格。完整原失败、flat PNG与capture_limitations保留，不宣称三个主题整窗视觉已验。
- before-r5完整观察177门、layout false原样／driver exit0；同条件source-r6 195门/exit0/provider0，正常整窗、窄窗原Qt像素及三主题bar/range均通过且已实际查看。窄窗完整5组有序3行132px，独立范围栏下一行；已知窄窗全局顶栏及播放器可用区域不属于本轮改动。原工程/报告/素材SHA保持。
- 新严格通用local服务Borlin→BerLIN与动画反例2门，通过真实快照检索、当前正文分层差异、正常revision应用/一次undo/redo及保存重开；不以mockAI或注入occurrence替代本地检索。

### 2026-10-06 冻结实测与额外实际缺陷
- 第一次完整冻结为 e6b0bf27… / f45cbe2a… /1093。固定源码 BuildTruth 前后1076raw/577compiled/7inputs/8assets errors0。正常权限 toolbar-frozen-r2 195、storage-after-frozen-r2 19、media-relink-frozen-r1 45均通过；默认沙箱 toolbar-r1 早期单实例拒绝 checks0，固定解释器前 storage-r1 缺Qt准备失败，原记录保留。
- 人类授权 DeepSeek 真实调用已使用1HTTP/200，48唯一cue validated/success48、fallback0/request_errors[]/failed_cues[]。实际已保存r53及5处canonical保持，16个组合/分轨生产导出通过；只有updated_at和3个正常view splitter尺寸变化。模型returned9全部拒绝，4个其他默认未选建议、8个invalid_output及5缺失关联诚实显示，不能称AI质量全过。
- 独立审阅发现三个CHICHOO local_review建议的真正跨cue span bug：候选行属于当前cue，但其聚合matches仍含其他cue坐标，切出“而且CHIOCH”/“IOCHOO被挡”等并绕过整规范名保护；勾选会真正改错字。本次未勾选故实际正文保持。按明确processing_id逐match过滤及范围/当前heard核实补修，不以默认未选视为安全；需要新冻结最终包，先前e6明确降为被替代验收对象，不对其宣称最终完成。
- 13秒5000目标实测5766.358kbps（+15.327%）未过原门。完全相同工程/范围/设置用未改87ba回退复现且两个成片逐SHA相同 b7240dd1…，属于既有短片边界而非本轮导出回归。e6完整真实67.653秒工程正常GUI导出95门通过：视频67.666667秒/4060frames（60fps量化）、1920x1080、目标10000→9645.381kbps。实际autumn/CHIOCHOO烧入帧已查看，原设计/时间/素材/原ASR保持，provider0；短片失败不回填成功。
- 模型175文件/15131368427B元数据与清理前一致；Main/MOSS固定解释器实际离线导入及锁定版本通过，未load大权重/推理/GPU。FireRedLLM登记11B非PE、Nemotron已登记解释器路径缺失，未运行/未修；批准两集合不覆盖这两路径，不宣称所有ASR环境健康。真实settings/报告与探测前后小文件保持。
- 跨cue修补完成：2个开始clean且=HEAD的product文件16+/3-；新13例修改前6fail/7pass，修补后13pass。8文件77pass/API0且无旧夹具/断言更改。明确processing ID不是稳定cue.id；每个match只用于其当前processing cue，并核heard、边界与完整Latin token。e6全17373文件/1950399155B运行后新增/删改0，固定源码后验BuildTruth errors0；无活动进程后同盘移回精确tmp/superseded-build-r1，0空间释放，不再作为最终入口。补修后唯一最终包正常local0API复验，已有真实云回执保留，不重复48条请求。

### 2026-10-06 唯一最终候选及实际交付
- 0.5.0/local-real-storage-glossary-toolbar-20261006，EXE3eb60e876bd23399f1a0fa386898e939deb19e7eab8e43d6db9e242c5051f904，Source746f2a1efe406f448b32fca7b3366b8dbd5f730d4d8c7099399f0b639cc4fdb1/1093，git4d9a15bbcad156ae09a16725c6237b3dc5551a03/dirty=true/build11:56:20Z。运行前后BuildTruth1076raw/577compiled/7inputs/8assets errors0；最终全部17373文件/1950400255B逐SHA新增/删改0。
- 新包同一真实工程正常local39门/exit0、独立26门，当前r53及5处已规范名字保持、本地建议/应用0/HTTP0；16个组合分轨字幕再次生产parser核对。cue16是“autumn这个位置不一定会真打”。初次5处正常apply/undo/redo/Save来自source-local-r3，旧e6的一次48条DeepSeek真实请求属于历史对象，不重新发送、不称新包live通过。三处错误CHICHOO切片消失；其他5条待确认关联继续显示。
- 新包toolbar-final-r1 195门/exit0、storage-after-final-r1只读实际19门/exit0、media-relink-final-r1完整资产正常另存/重定位/保存/旧cache清理45门/exit0，均provider0。Root逐看直接整窗、1000x700逻辑窄窗三行132px、实际设置after7.21GiB、native重定位时域及53484B样本旧cache消失原图；独立最终审阅再次核实际32720叶子absent、1个1474B日志在，35载荷入口absent且35个人配置SHA保持。
- 新包export-full-final-r1 95门/exit0/provider0，真实67.653s工程完整1080p60/4060帧/视频9645.381kbps（目标10000）/AAC，全片83345556B SHA db29e96a73bb1dfea776017b87e0726a14cc27462f326d74867f14209823625e，与补修前逐字节相同；autumn和CHIOCHOO烧入帧已逐看。before-start原图仍8000为取图状态限制，真实Start冻结10000/argv/包测量及成功图为证，原图不修饰。
- 批准真实历史+开发两集合实际79566143856逻辑B（74.10GiB）删除。独立fresh after原因明确，uv4.81GiB未执行；四根after182.812GiB非原子/94errors/4599links且早于本最终包，不称296GB完整统计。模型175文件总15,131,368,427B与小文件SHA保持、Main/MOSS实际offline导入通过；未大权重推理/GPU，FireRedLLM11B非PE及已登记Nemotron缺解释器保留。真实settings/报告/ASR/原素材/daily/87ba/r4保持，只有授权库r53及当前工程正常Save发生。
- 自有旧e6 source/payload和两PyInstaller work精确4目录回收3,828,151,675逻辑B；固定构建15642清单比对仅两product差异和新13例测试，原两文件字节+历史evidence保留，可据当前完整source还原前对象。fresh安全检查精确workspace内/no-reparse/尺寸数量/无所属运行进程/最终EXE SHA保持。此自有构建回收与两个人确认集合分列，不混算卷free观察。
- 三主题Qt整窗单色在旧新共同复现，bar/range像素/Paint已核，其整窗视觉未签收；默认入口/窄窗/恢复整窗已核，原失败保留。13s/5000旧新相同SHA的+15.327%失败继续保留。无ASR重跑、音视频上传、日常提升、Setup或发布。
- 全部验收项按授权范围完成；AC中的uv“形成可执行计划”已落实，但实际工具集合清理仍未授权/未执行。最终README、分项证据索引、状态/架构/已知问题同步，计划归档。构建身份固定于4d9a，后续文档提交不宣称新产品build。
