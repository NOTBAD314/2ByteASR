# CLI 词库核验与校对生产闭环

## Goal
按 2026-09-15 用户完整续接要求，先关闭词库/校对长输入 P0，再继续现有字幕边界、重叠、native 重影、AI 三稿闭环与严格播放门。共享传输及预算，不建立平行客户端。

## Non-goals
不改用户配置、工程/识别 schema、默认旧 EXE；不切换 Provider，不 push，不覆盖已有 README 修改。不删除旧缓存、环境、原片、唯一参考或 tmp 外文件；仅清理本轮拥有的可重建文件。无外部视觉审核。

## Acceptance criteria
- [x] 运行路径/HEAD/SourceSHA/Provider/CLI 版本与历史错误逐项取证。
- [x] 术语、校对、断句、设计/精修/数值 patch 统一独立字符/字节/最终启动链 UTF16/token 预算及脱敏诊断。
- [x] 官方长输入协议；并发请求资源隔离、取消/超时/子进程退出后清理；模型预算仍生效。Grok 已真实验收，agy/Codex本轮协议回归不冒充新增真实模型验收。
- [x] 最终请求按 cue/候选边界预算分批；完整 ID、speaker、时序守恒；单条异常有界降级。
- [x] 联网有实际检索证据，保留已核验词及原自动改名门槛，全局冲突拒绝，三种核验状态独立。
- [x] 确定性错误不退避原样重试；局部成功缓存复用、回退不缓存；完成汇总及重试入口准确。
- [x] 29999/30000/30001/30509/33636、转义、超上下文、四并发、取消/超时、合并/部分失败与设计回归。
- [x] 同一已有 Grok CLI、隔离正常 UI、合成原神 13 词/80 候选/6 批等价工作量真实完成；保存新进程重开，真实费用/未知费用分别记录。
- [x] 已复现的native非重叠双说话人重影关闭，前后同夹具runtime像素证据齐全。
- [x] 旧HTML仅查已知同SHA副本；确认基线缺失，无法复验，不用新输出替代。
- [ ] 高级极短cue首帧及重叠完整cue集合通过；当前仍有实际失败。
- [ ] 正常AI三稿生成、预览、选择、应用、保存、新进程重开；当前Grok总预算内正文0。
- [ ] 严格连续播放四门全部通过；当前3项未过。通用源帧PTS已取得唯一匹配样本，8个播放采样仍不确定。
- [x] 最终同版本完整回归一次；构建门未满足，交付准确源码入口/版本，核对另一任务更新的默认包。状态/架构/精简交接及分块提交已落实。

## Current state
最终受测提交cfa30d4，SourceSHA f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a（597输入）；314文件一次全量2753通过，正常P0 UI及新进程重开同源码通过。收尾仅文档和本轮tmp清理，未改生产/测试输入。以下入口状态用于保留接手时取证。

入口 HEAD acdc3b84c2a3c7ecc1d188edf06afc9ec47e8b1a；已有用户修改 docs/reports/archive/2026-09-12-cli-playhead-html/README.md 保留。README(6).md 未以该名称提供，用户点名的正式交接为 docs/reports/archive/2026-09-12-storage-boundary-cli/README.md。完整粘贴要求、AGENTS、架构总览、PROJECT_STATE、当前活动文档及相关验证/Recognition/Studio架构已分段阅读；历史停止/外发规则按本轮用户明确指令处理，不扩张为其他旧计划的功能开发。

## Tasks
1. 只读版本、失败调用链、CLI 协议、tmp 起始体积与保护文件指纹。
2. 复现当前生产入口；共享预算/传输/诊断和确定性错误分类。
3. 按最终请求动态拆分、核验证据/状态、局部缓存和完成汇总。
4. 定向自动化与真实隔离 UI 闭环，逐项记结果。
5. 接续旧播放/AI 门，最终完整回归、交付版本及本轮 tmp 收尾。

## Verification strategy
复用 .venv-main；测试只隔离进程、QSettings、TEMP 和数据，禁止每文件复制依赖环境。原失败保留；真实调用与离线 fixture 明确标记。本轮工作目录 tmp/cli-terminology-20260915。真实调用使用既有 Grok 会话及 grok-4.6，配置仅隔离副本；不得读取/复制凭据。性能测试串行、无构建/编码并跑；所有 UI 结论须 runtime/像素证据。

## Findings
- 只读 CIM 查询没有运行中的 2ByteASR/Python/Grok/agy 实例。
- 默认 dist/2ByteASR/2byteasr_build.json 和用户最后 build_identity 同为 99df3e1 / SourceSHA 6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e（536 输入），frozen 路径是默认 dist。根 C# 启动器优先该 EXE。
- 精确失败日志 auto_asr_20260912_215146_62284_a4af9e.jsonl，job c9e07c7c46644307939735d276c8f3fa，grok_account/grok-4.6。33636/30509 是旧字符守卫；多个批次 cli_pid=null 后 WinError206，具体抛出操作仍需旧代码/进程日志及隔离复现确认。
- 当前 CLIProvider.complete 已统一 prepare_input，Grok >8000 argv 或图片使用 prompt-file。polishing/domain_terms 均走 provider_for_stage broker；当前问题不是仅设计入口接入。
- Grok _request_command 默认 disable-web-search/deny*/空 tools；domain_terms 传 enable_search 未进入该命令，提示词联网不能算真实检索。
- polishing 的 request_too_large 未进入拆分集合，仍进入通用时间退避；domain_terms 同样任意异常重试。broker 持有共享 adapter 的可变进程/诊断字段，需要并发所有权审计。
- 当前 .venv-main 存在；沙箱内原生 psutil DLL 拒绝加载，后续必要原生验证使用审批后的同一环境，绝不通过新建环境绕开。

## Decisions
用户新消息授权本轮真实合成核验与正常生成；旧报告中上一轮调用次数上限/不再外发是历史数据，不是本轮指令。保持实际任务 Provider；用户随后 DeepSeek 成功日志不作为 Grok 修复证据。

## Progress
- 用户随后明确追加要求独立验收包；已按同一SourceSHA构建e632528，Build Truth零差异，冻结正常UI6批96条与保存重开通过，默认包不替换。带已知限制的交付和新增tmp清理归属独立打包计划，不将本计划未过的播放/AI门改判通过。
- 最终空间快照audit-end-final.json：tmp逻辑42698806998→48641523369字节，706786普通文件/6237重解析点跳过/0错误；本轮目录保留2329892266字节。全局增量含另一任务构建/备份，不能归因全给本轮。原audit-end.json及起始审计保留；用户README哈希不变，根启动器/默认包变化明确记录为另一任务。结束SourceSHA仍为f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a。
- 存储收尾：删除本轮12个已退出且可重建的新环境，261464文件/6706006766字节；另清理73个隔离Chromium/GPU生成缓存目录及33份与仓库保留原字体SHA一致的测试副本，4146文件/968046948字节。累计265610文件/7674053714字节，逐项目标全部确认删除。仅本轮tmp路径，旧37环境/其他任务备份/原始失败/原稿/视频均保留；两份逐项清单及删除回执完整，最终同口径复扫单独记录。
- 最终同版本完整回归已结束：cfa30d478ce84c8d1a6d4b9bcd83014ee25e9be6，314文件/2753 passed/0 failed/0 errors/0 skipped；所有文件与总执行器退出码0。compile、entry_compile、release_hygiene、source_and_tests_unchanged全部0。起止SourceSHA同为f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a（597输入），测试/辅助文件SHA同为664aa3d025595c1097fbe08a51d93ab30f2ff7beda3b46deaa458f0b2e7fc345。首轮与70项补测不拼入本数字；开始本轮自有环境清理和同口径空间复扫。
- 最终正常UI在cfa30d4 / SourceSHA f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a上缓存重放17.0秒：6批/96条成功、0回退，保存及新进程重开同源码，设置不变、新增Provider调用0，已亲看完成页。最终314文件全量正在同版本运行，期间仅改文档和本轮tmp脚本。
- 默认包由另一桌面入口任务更新为8cd1730 / SourceSHA 10e750e46b296a0f9546a30972d04d66cb06664ffb6d727430b26f0eb37bb110。本轮只读核对585原文件/309编译模块：生产模块全部一致，仅scripts/run_test_suite.py与最终源码有差异；不能把包内SourceSHA写成f4207a1，也不能继续说当前默认包完全不含本轮修复。该包尚非本轮播放/AI验收通过的独立交付。
- 首轮314文件完整结束：2745 passed/6 failed/0 JUnit errors/0 skipped，另1文件Qt进程AV，不能遗漏退出码；发布卫生因另一任务新文档本机路径失败，源码与测试指纹也在并行提交后变化。原件full-regression-final保留。五个旧夹具补真实协议：agent_response、agy stdin/进程pid、polish完整checked_ids、样式视觉事务、Qt窗口持强引用期显式删除；Ctrl+A代码与100ms门不动。六失败文件完整复核70过，编译/卫生/指纹均过；集成文档仅改可移植示例路径。执行器指纹补含tests/conftest及辅助Python文件。下一步锁定最终版本一次完整回归，不把该70项补测拼进最终全绿数字。
- 收尾取证：只查两份删除清单和已知preset-export/cli-playhead-html目录，确认旧95,582,880字节HTML视频已删除，无同SHA副本，基线缺失无法复验。all-real-call-ledger分开P0 21次与正常AI 1次，已知$0.56424048+2次未知；未再次请求模型。50ms静态唯一失败精确为媒体2.500秒cue-12应A却见B。314文件完整回归从df19515开始，期间另一任务提交d2f22da；原跑保留，结束时指纹门不能当作最终同版本通过，需在代码稳定后单独完整运行。
- 第五里程碑：advanced50ms 为60fps/20条无动画身份夹具，静态649帧中连续1帧不符，HTML651帧零失败；不把短样例HTML通过推广为1000条或所有动画首帧已修。overlap100ms 三路各6个重叠帧未满足完整可读cue集合；亲看接触表，native是同作者位置A/B叠字，静态/HTML为单cue所有权，不能把二者写成同一个根因。新增union像素判据要求每cue独有字形>=85%且至少100像素，保持单体IoU 0.4；相同/遮挡字形不能证明多cue。空白与首帧内容分列。strict-light保留224cue/双speaker/动画/面板，112起点全部采样；四门实测38.3562/45.1652/33.2225/12.2072ms，仅心跳过，没有调阈值。
- 通用离线PTS取证入口scripts/match_visible_frame_pts.py：复用本轮7.91MB无条码30秒testsrc源，独立WGC正常UI录像588帧；直接解码1800源帧的有理PTS，用无遮挡ROI逐像素匹配，全局最近距离有界剪枝。379帧唯一匹配/209不确定；播放期131匹配/8不确定/0无匹配。输出不会给不确定帧伪造PTS，不声称mpv提供原生PTS或显示器扫描时间。VFR时间戳、重复帧、错误画面和全搜索等价测试4过，重叠判据3过。旧录像/输出未覆写。
- 环境损坏集成测试复用本轮新建main/moss两个槽，environment-preflight 19项/576.25秒通过；未改旧37环境。完整回归执行器新增开始/结束生产SourceSHA及测试输入SHA核对，防止不同代码轮次拼为一次全绿。另一并行用户任务的Windows文件接入已提交f4e464a，本轮不修改或回退其文件。
- 第四里程碑：0532d07 正常 UI 缓存重放16.8秒，完成页展开显示6批/96条成功、0回退，保存和新进程重开通过；新增Provider调用0。原生双说话人重影在native24-before复现（17边界/60连续像素失败），底层命令探针查到CaptionBoundaryPublisher绕过前景记录额外发布overlay1。根因是PlaybackCaptionCache对含fitLocked/lineCount等测量字段的snapshot.style_recipe重新路由，普通ASS被误判remotion。改用原始作者recipe，与GUI仲裁一致。native24-after 589个WGC帧、条码有效率100%、边界/连续/seek/scrub均通过，失败0，底层仅有暂停编辑框overlay2，不再发布普通字幕overlay1；已亲看播放图。独立mpv四参数对照原本均无重影，排除视频/ASS本身；没有更换VO或关闭动画。
- 正常AI生成单独1次：request 75665eed54f94449ad0612471e89fc03，Grok4.6/high/1.0.5，prompt-file，原有300秒总预算；启动成功，思考最后150.98秒，有效正文0，300.25秒provider_total_timeout，解析/预览/选择/应用均未执行，费用未知。原流与阶段诊断保留，不提高超时或把思考当正文。名称metadata子修复固定25秒未扣主请求耗时，改为共享剩余总预算并独立记录调用；292/301秒边界测试通过。生成/技术修复两文件24过，后台原生/高级路由最终6过；新测试夹具先缺media/default的失败均保留。
- 第三里程碑：校对协议升为 correction-edits-v3-coverage/polish-v32，必须完整同序 checked_ids 才计成功；coverage-r2 六文件78过，后续 group-search-r1 五文件70过，分别记录，未称全量。实际正常UI首轮因验收接线错误两次未进Provider；第三次12个真实校对子请求完成全部96条，但术语固定候选重复上下文使单条仍超预算。该失败原件与错误的脚本 passed（漏检术语状态）均保留，断言已补齐。候选改引用现有完整证据ID、保留频率/优先级后，第四次正常UI完成6批真实检索/96条证据/80候选/13已核验词；6个校对外批全部缓存命中、0重复校对调用。首次校对及重试分别309.3/333.1秒。阿雷奇诺经本地已核验词修为阿蕾奇诺，证据不足的洛琪娜保留；网络核验无达到门槛的新映射。正常保存、新进程重开正文/ID/speaker/时间/状态通过。运行与重开期间另有源码演进，各自SourceSHA已记录，最终同版本复验仍待执行。
- 正常UI真实调用18次（12校对+6搜索），已返回费用$0.45919128；连同前述3次探针，本轮当前21次Grok，已知费用$0.56424048，另1次长输入探针费用未知。每请求ID/阶段/用量/耗时/预算/文件SHA/清理在 tmp/cli-terminology-20260915/p0-real-ledger.json。实际纯合成25800字符、转义后34435UTF16的旧式argv，在 subprocess.Popen/CreateProcessW 原生抛WinError206，模型进程未启动；排除素材标题与文件创建路径。
- 断句也按最终系统提示+JSON+schema在完整segment边界装箱，异常单条回退，成功子批次独立缓存且共享总重试池。HTTP百炼原 extra_body 在ASR专用transport被遗漏；同一HTTP边界改用同host/模型的官方DashScope检索来源协议，纯结构来源证据才计成功（官方文档 https://help.aliyun.com/zh/model-studio/web-search ，该协议定向测试通过，未真实调用百炼）。
- 完成页全部校对任务默认展开任务汇总；真实重试已验证成功/失败两种标题与重试按钮，展开后的最终像素复验待缓存重放。测试执行器继续复用 .venv-main；只有环境损坏/离线安装集成测试保留2个可重置槽位，替代每个用例留一套环境，不触碰旧37个venv。
- 第一实现里程碑（尚非 P0 完成）：新增生产边界复现原为 5 过/6 败，共享文件/stdin、实际启动链预算、CreateProcess 206 分类、agy 思考/正文区分及 broker 请求实例隔离后，4 文件 22 项通过。随后校对完整请求装箱/单条拒绝/部分结果元数据、取消缓存守卫、断句确定性失败先拆分、Codex 共享输入预算及两个旧设计 argv 守卫清除，5 文件 38 项通过。两组运行分别记录，不合并称完整回归。证据 tmp/cli-terminology-20260915/{baseline,transport-r1,pipeline-r1}。
- 本机 Grok 1.0.5 (5115b46bc9)、agy 1.2.1；官方 agy headless 文档明确 event=user/message.content 的 NDJSON、关闭 stdin 后等待当前 turn 完成，schema 接受文件路径。参考 https://antigravity.google/docs/cli/headless/ 。尚未真实模型验收，不把 mock 参数检查当真实收到正文。
- SourceSHA 入场仍为 93ca5591bc92d82eeeaea492459093ad1f76516279a53e3e85fcfc9084797f8b（590）；tmp 660844 普通文件、逻辑 42698806998 B，3849 reparse 跳过，无扫描错误。GetCompressedFileSize 返回与逻辑字节相同，不能据此断言磁盘 allocation 四舍五入统计等于上轮口径；最终需按同口径复扫。用户最后活动 profile 已为 DeepSeek，隔离验收明确重用失败任务已有的 grok_account/grok-4.6，不修改当前用户设置。
- 第二实现里程碑：Windows request Job Object 在 suspended spawn 后绑定、只终止所属进程树，确认子进程退出后清理输入。实际本地 Python CLI 协议夹具覆盖四并发、取消、超时和孙进程持有 stdout；transport-r2 为27过。该夹具是本地协议测试，不计为真实模型收到正文。
- 联网改用 Grok 实际 web_search，收集 completed tool-result；agy 官方 NDJSON 解析器负向探针明确在第0模型 turn 拒绝不支持的 block。术语去重/有限上下文/语境优先级、批次 checked_ids/unchecked_ids、全局冲突拒绝与三态汇总已实现。空映射不再自动代表整批核验完成。
- 校对子批次独立缓存，成功部分复用、权限拒绝不重试；输入/输出两种拆分共用总重试池。stage/api cache 都拒绝取消迟到写入。完成页显示批次/字幕计数、原因和重试入口；任务状态保存在现有 generation_metadata 字典，未变更工程 schema。界面像素闭环仍待验证。
- pipeline-r3：4个实际存在文件44过1败，另2个文件参数名称错误未运行；旧注入测试需改用命中词库的文本才能同时验证相关词库裁剪。pipeline-r4 新增超长cue在旧 SequenceMatcher 等值路径耗时，停止已确认属于本轮的测试进程树，日志保留。提前做完整目标正文最低预算检查及完全相同 ASR 快速返回后，pipeline-r5 五文件62过/0败/0错，编译/卫生通过；包括12项新增预算/核验/缓存/重试/迟到结果测试。
- 真实调用账本（均合成，当前3次Grok模型调用；AI主题正常生成0）：grok-long 为33636字符/84632原文UTF8，首中尾3标记完整返回，8.156s，argv34456→962 UTF16，费用未知；grok-search 首轮实际检索后web_fetch权限拒绝，50.016s，input46045/output800/cache33280，费用$0.0786002，失败原件保留；grok-search-r2 仅允许服务器web_search，33.656s完成，2份实际搜索结果，input18730/output1404/cache4992，费用$0.0264492。仅两次已知费用合计$0.1050494，长传输费用未知，不计为0。证据都在 tmp/cli-terminology-20260915 对应目录。尚未完成正常UI的6批校对闭环。

## Blockers
未满足构建门：高级静态极短cue首帧仍有实际失败；高级渲染所有者仍为单cue，原生同位置重叠字不可读；严格四门3项失败；同Grok正常三稿在300秒内无有效正文，预览/应用/保存重开未执行。不能通过延长旧字幕、关动画、删speaker、加超时或虚构稿件销号。最终完整回归已通过，旧HTML基线缺失无法复验；本计划因上述真实未过项保持active。
