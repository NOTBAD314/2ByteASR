# 2026-10-05 完成页宽幅与视频目标码率

## Goal
完成页在实际大窗口中宽而清楚、靠顶部且上下同列；目标视频平均码率沿真实配置、队列、编码与成片测量生效。保留先前姓名、术语、重叠位置、来源和时间轴修正，独立候选交付。

## Non-goals
不提升日常、不推送/发布、不修改用户源视频/成片/工程/配置。无填充、噪声、重复帧或元数据伪造码率；不新增CBR功能、不全局改变DPI/全站字号、不重跑ASR/LLM、不用GE识别日志证明洛克导出。

## Acceptance criteria
1. 常见宽屏主体85–90%可用宽度，目标88%；顶部24–32逻辑px；三列上下各按钮左右边缘误差≤2逻辑px，列间距16–20/排间16，末尾承接剩余空间。
2. 摘要标题28–32、主标题21–24、正文14–16、次按钮15–17；fold46–54、主卡180–210、次按钮48–56，以字体最小尺寸防裁切。中文/英文/日文、普通/最大/最小窗口及真实DPR1/1.25/1.5几何、整窗图与正常业务验证。
3. UI不失焦/失焦、推荐预设后手动输入、保存重开、直接与队列均冻结同一有效配置；目标是视频平均码率，单位明确，质量模式冲突参数排除。
4. 真实软件x264及自动选x264，以代表游戏素材5000/10000/20000实际执行响应，完整159.4秒真实工程10000时实测9000–11000kbps。单遍达不到时再引入可重复输入的两遍，不套给所有硬件。
5. 普通字幕与实际Advanced Visual/已有复杂透明合成路径保留原1920×1080/60/时长与字幕；记录每个实际Popen参数/用途/FFmpeg版本/退出/回退，最终stream/packet独立计视频音频总码率及画面对照。
6. 音频复制/无音频/混音、范围、中文空格路径、取消重试、同名保护与回退配置回归；无硬件实测不冒称硬件通过。偏差显式报告且保留产物，不静默删除/无限重试。
7. 最终独立候选源码/编译BuildTruth、正常启动及真实导出签收，保护快照与并发外部人工更新分类，更新状态/架构并完成此plan。旧五项plan由同一最终候选保留验证闭环。

## Current state

两项主修订及最终候选验证已闭合，最终签收于2026-10-06。独立候选仍保留全部相邻onedir目录，不提升local-completion-symmetry日常。16驱动组/同帧媒体及混音/保护/运行后BuildTruth通过；实际stream-copy、物理Windows缩放/真人IME、GPU与分段并行未签收，详情明确，不冒称所有环境通过。

## Tasks
- [x] 读取新完整请求，分工只读调查实际UI/导出后端/源和成片对应关系。
- [x] 固定新before/dirty、用户输入与实际运行入口/构建身份，区分旧日常与当前候选问题。
- [x] 完成页Qt原生父子链/宽度/字号/共享列调整及定向测试。
- [x] 导出有效配置/手动值提交/队列冻结/共享码控构造与日志/测量修正及定向测试。
- [x] 串行正常窗口/真实码率样片与完整工程/画面质量；单遍达到目标，无需两遍。
- [x] 独立最终构建/BuildTruth/正常EXE实际矩阵，用户保护与逐项验收；未测环境/stream-copy单列。
- [x] 状态/架构/交付/精确增量，完成两份相关plan并归档。

## Verification strategy
Qt per-file offscreen；正常GUI/真实编码/GPU由root串行，私有desktop和明确tmp profile/trace。读取用户输入，复制为测试工程、日志及源媒介只读；输出仅tmp独立中文空格路径。先捕获真实旧任务命令/ffprobe，再复现直接/队列配置与真实编码，最后同构建/DPI整窗几何与成片stream/packet/全片解码。故障注入与真实执行分开。

## Findings
- 用户截图不能单独证明版本/编码器/CRF；只读实际日志2026-10-05T20:58:34.299+08配置为libx264/crf20/bitrate=null/advanced/0–159.4，并绑定实际洛克工程、罗兰输出与20:59:32.733成功事件。成片视频5134.903/音频194.491/总5342.192kbps；源视频10795.65kbps，均1080p60/159.4/9564帧。后续已核原洛克实际Popen无-b:v、CRF20；时间/路径/大小相符但缺job修订/输出SHA，不扩大截图关联证明。
- 日常UI有前置stretch4/底5与独立次按钮组；当前源码/r6已顶部共列但maxWidth1120、160卡/20标题/13正文/14次按钮仍不满足新88%/正常字号目标，不能仅称旧版本。
- `StudioExportWorkspace._render_settings` 仅quality=custom读取rate_control，推荐分支强制crf/cq；`_rate_control_changed`只显隐/摘要且bitrate编辑不标custom。需实际日志+每个Popen确认完整丢值路径，不能只改提示。

## Decisions
UI代理只动completion组件/Qt完成页/其测试审计；导出代理动studio_export_ui的导出配置方法及独立后端/队列/测量模块和测试；root负责共享数据/文档、冻结、真实GUI/编码、保护和最终构建。开始编码前先测实际单遍ABR表现，再决定是否需要两遍；不因已构建而掩盖缺陷或扩大原五项功能范围。
正确单遍生产路径在完整真实工程实测10327.955kbps（+3.28%，目标10000），因此两遍条件未触发，本轮保持ABR。不能把内部手动正确job结果当成已证明GUI或最终EXE传参；后两层单独验收。

## Blockers
无已确认阻塞；用户当前工程可能持续编辑，按读时snapshot保留并分类外部更新，不回滚。物理Windows系统缩放/IME与协议倍率验证各自明示，不把工具控制倍率当改用户DPI。硬件实测按实际设备能力确定。

## Progress
2026-10-06 最终签收：同一0.5.0/local-completion-bitrate-20261005候选16驱动组通过，Source9b280f95…/1039、EXE0fc95ae2…47c760，所有GUI自然exit0/provider0；运行后BuildTruth仍1022raw/541compiled/7inputs/8assets errors0。五组完成页1382/1382/1382/1418/1418，1320×850时主体1128/viewport1284=87.85%、导航下28px、主次同列左右差0、列18/排16；英文共同最低215–216、小窗自然滚动。root实际查看原整窗三语/窄窗/自然DPR1.75和同尺寸最大化before/after。
software/auto各5000→4733.350、10000→9553.570、20000→19141.643kbps，实际libx264/ABR；完整62cue/9manual、159.4秒/9564帧/1080p60、目标10000→10327.760753(+3.2776%)、音频194.491612/容器10535.050kbps，完整解码与偏好保存重开通过。queue132门冻结原revision/10000/40–60，在实时改字/UI5000/41–59后不变。Native无音频3片、透明Remotion3片、编码中取消/同名SHA及retry、混音双轨PCM均真实执行；混音增益.750741480/期望.752375877，误差-.217231%，实际volume/amix脚本原与留存SHA相同。
独立画质candidate-quality-r2通过：源/旧/正常源参考/候选全片packet时长可靠；40/80各8秒480帧1920×800同场景ROI SSIM，旧.989543/.989801、正常参考与候选均.994121/.993733。两处四片完整1920×1080图、Native/alpha1秒原图经root查看，字幕正常粗体描边/画面保持；指标排除不同字幕，不能称无损。r1的相对路径审计cwd失效保留，仅修tmp helper绝对路径后r2，产品不改。
补充只读音频边界发现并纠正先前记录：源码native-copy-edges-r2和最终候选都实际AAC192k，真正流复制没有签收；7处copy→AAC/graph快路/_job捕获分支与本轮before逐字/逐SHA相同，整文件并非未改，原摘要不能作copy证据。本轮没有扩大成既有音频策略修复。Remotion冷渲染135.078s、内层n7.1 ProRes4444/1200帧，保留关闭compositor的EOF警告；后续拼接/Node/子FFmpeg0及最终解码通过，主FFmpeg9.0。后两目标命中SHA核验cache。
最终原五项六组67/67/67/30/279/67，各UI另外3实际面板门；源码61+3单列。首术语目录guard拒绝失败保留，仅复制byte-identical service-r9回执到owned namespace并重绑派生source_receipt路径，新r1b六组pass，候选未改。新16保护原件全部SHA保持；旧49为48原样+1有6项外部人工学习增量/unexplained0，不回滚。物理Windows100/125/150、真人IME、GPU、分段并行、真实音频流复制和全量新ASR仍未签收；受控倍率/自然1.75及协议IME有实证。日常/launcher/Setup未替换，无发布或push。状态、架构、ADR、交付与精确增量更新，计划归档。

2026-10-05 同一最终EXE五组完成页已全部自然通过：JDG实际DPR1/1.25/1.5各1382，洛克1/natural1.75各1418；BuildTruth1022raw/541compiled/7inputs/8assets errors0，actual Win32 command/PID与frozen packaged/source/EXE身份全部硬核。原五项前三姓名/审核UI各61通过，术语QA因旧service-r9回执路径不在新output.parent而保护拒绝，启动异常/owned timeout60保留；这属于审计输入命名空间，候选不修改。仅派生复制byte-identical trusted回执及重绑owned replay path，原plan/SHA/提案保持并单列证明，新tag六组重验；不为了通过扩大产品目录保护。
2026-10-05 最终代码冻结并独立构建build-r1：bd002425/dirty，Source9b280f95…/1039、EXE0fc95ae2…/14732886bytes、channel local-completion-bitrate-20261005。BuildTruth零差异，同一EXE完成页5组/原五项6组/导出完整矩阵串行验收已启动，尚未提前签收。审计增加软件/auto各三码率、同名SHA与等待实际活跃主编码后取消；16纯审计门通过。实际Popen引用的滤镜脚本在tmp销毁前保留脱敏文本、原与保存SHA，10纯日志门通过（旧6重复不求和）；该证据窄修bd002425里程碑提交。旧mixed源PCM增益0.750741与期望0.752376偏差-0.217%，但旧日志实际-/filter_complex临时文件已删，第一次独立graph门失败保留；最终候选将生成实际引用graph，不反补旧证据。
2026-10-05 源码queue-r1 132门/真20秒冻结10000及revision，提交后实时改字/配置5000/范围41–59不影响旧job。native-none-r1 243门/3真片及-an；alpha-r1 243门/三真片，5000→4742.358、10000→9559.929、auto20000→19055.498kbps；首片cold Remotion真实ProRes4444/yuva（不是完全无损）/1200帧和Node child完整stderr，后两命中经SHA校验缓存，源视频直接进final编码。native-copy-edges-r2 263门/两成片，当时摘要误称actual-c:a copy，最终复读实际argv为AAC192k，流复制不通过；编码中途取消/正常retry、same-name原产物前后SHA通过。原staticAdvanced虽然UI请求copy，实际graph转AAC192k，口径纠正，不拿presence门冒称复制通过；混音独立派生两轨fixture全部62cue/9manual保留，queue-r1真执行132门。自然completion洛克actualDPR1.75 1418门通过，无Qt倍率覆盖，不改物理系统缩放。
2026-10-05 正常源码真实导出已过首批：controls-r7 155门/0encode，实际键盘popup解决私有桌面模型item宽度与全局cursor限制（r3–r6失败保留，不当产品配置bug）。short-r1 243门/三份40–60秒真实staticAdvanced/copy音频：目标5000→4733.350、10000→9553.570、auto20000→实际libx264/19141.643kbps，均1200帧/1080p60/全片解码且actual-b:v无CRF、完整stderr及packetprobe签收。full-r1 95门，正常完整159.400秒/62cue/9manual/copy、10000→10327.761kbps（+3.28%）、9564帧，全片解码/保存重开偏好通过；root直接查看40秒完整PNG，字体为正常平滑粗体描边，裸参考Cubic异常不混作本次画面证据。队列/普通ASS/透明/无音频/取消及最终EXE继续串行验。
2026-10-05 新QSV/AMF target支路仅保留平均-b:v、不携带旧max默认值；limited继续显式max。本机-h静态帮助四项保全，仅CPU参数/能力说明，不当GPU码率实测；新增48纯参数门及15纯回退再次通过，145定向/交叉文件门计数不含重复跑。新增真实审计/边界测试及ADR分块commit1f5fd8c5；QA setup-marker边界两门通过，源码验收此前刷新repo安装完成时间标记单列，不回写或声称整个源目录运行时零变更。
2026-10-05 完成页source-r5：JDG受控DPR1/1.25/1.5各1382门，真实洛克main+报告DPR1为1418门，全部normal quick_start/GUI自然exit0/provider0；完整36组截图及同窗口before比较保留。英文最长文字最低215使共同一排215，r4的逐卡上限门错误已按共同row最大文字最低修正，文字/字体/实际高度与共列门未放松；r4失败329门保留。r3沙盒运行未取得instance-owner/无GUI结果，已仅结束核实自有私有桌面进程树；后续真实GUI采用已授权escalation。自然WindowsDPR另验，不冒称已改100/125/150物理系统缩放。
2026-10-05 后端新29门与交叉53门=82通过；分类补核test_studio_render整文件11门确含真实320×180/1s fixture/probe及两生产ASS短片，另static_caption_long_command3門两真实短片；不能统称纯单元，未作GPU最终签收。新增15门严格禁止实际Popen/probe的target回退模拟通过：auto/h264_nvenc注入失败及copy→AAC保留三目标/工程修订/range/log，生产11SHA保持。8个安全新模块/测试分块提交e4c3ba0a，其余继承dirty保留。
2026-10-05 完成页源GUI r1暴露审计错误（全局i18n minimum50/max52但实际52，不能要求min=max）；仅改门为真实尺寸及字体内容边界。r2在298门后又发现真实短窗压缩：两次按钮50而第三52，窄修CompletionSecondaryButton本地font-aware52尺寸提示，保持三按钮等高真实门，由滚动承接；43项离屏（含实际MainWindow三语短窗/恢复）通过，r3三倍率及洛克报告串行复验中。
2026-10-05 导出源正常入口controls-r1/r2均保留失败：r1审计没有从Home导入工程；r2真实Import阻止了被重绑媒体路径但未重算完整性封印的tmp autosave。第三代理只修审计派生输入并校验原envelope，不回退或覆盖用户工程。后端新增25门及既有26门通过，preview水平滚动310/74两失败已在封存before源码精确复现，不把它们冒称本轮通过。
2026-10-05 ABR决策参考的裸QApplication没有复用生产_app_font，画面文字落到了Cubic fallback；该参考只证明真实单遍码率，不作用户设计画面签收。正常GUI使用真实字体初始化，后续同帧画面及原工程设计由该路径单独验收，不以新增字幕区域的全帧差分误称压缩损失。
2026-10-05 已读完整新请求、沿用项目manager skill与AGENTS；三个代理先只读调查，root建立本plan后协调实施。旧五项修正保留，新范围只完成页和码率。
2026-10-05 新before封存1593源码/测试/相关文档文件、git status与原始dirty/staged patch、14用户材料（main/autosave/报告/日志/原源片/旧成片/三图/请求）。daily EXE f359c940…/根launcher53772f41…保持。此时未读到活动产品进程，不能断言截图运行版本；UI来源差异由封存源码与包元数据证明。授权completion与导出代理实施，第三代理编写正常入口导出审计。root串行启动r6 before三倍率，100%正常exit0/1288门，保留同尺寸完整图和几何；后续使用当前洛克报告另做业务完成态，不用JDG证明该导出任务。
2026-10-05 原旧五项置信度最后正常GUI源验通过：recognition-new48-source-r3 61主门+3真实审核面板，尾段显示投影缺词提示且无占位0%置信度。115定向/37交叉保持。旧r7不再构建，统一候选改为local-completion-bitrate-20261005。
2026-10-05 r6修改前三倍率实际DPR1/1.25/1.5各1288门、自然exit0，普通/最大化/窄窗/三语/折叠/保存导出整窗图保留在completion-before-r6-*。这些是受控子进程Qt DPR，不冒称已切换操作系统物理缩放。当前Qt原生坐标无页面fit/缩放。Qt/FFmpeg/ffprobe官方页面经agent-reach阅读后端保存；highdpi TLS失败改为官方直读成功；web MCP不可用，不将网页版本当本机版本。
2026-10-05 封存源码生产ABR完整真实工程（abr-baseline-10000-full）：较新autosave9人工改字保留、62cue/staticAdvanced、libx264/target10000/medium；实际argv与完整stdout+stderr（仅诊断loglevel提升info）保留。成片视频10327.955/音频194.491/容器10535.250kbps、209914860bytes、159.4s/1080p60/9564帧、生产全片解码签收，61.9s。目标输入绕过旧UI仅用于决定单遍方案；后续正常UI/队列/新候选仍必验。

## Acceptance outcomes
1. 达到：常规87.85%、max宽幅、top28、共列左右0/列18/排16，实际完整窗口图与几何。
2. 达到三语/普通/最大/最小、正常字体与自然滚动；字体内容需英文215–216大于主卡参考上界，明确防裁切。受控Qt 1/1.25/1.5及自然1.75通过；物理系统100/125/150未切换。
3. 达到真实控件未失焦/失焦、预设再手改、重开和队列冻结。
4. 达到软件/auto三档及完整工程10000→10327.761，保留实际-b:v与ABR stderr，单遍满足±10%。
5. 达到普通ASS、staticAdvanced和派生Remotion透明代表路径、实际进程与包统计、同帧画面对照；真实分段并行/GPU未验。
6. 已测copy请求实际AAC既有行为、无音频/派生混音、范围/路径/同名/编码中取消及重试，before精确分支未改变；真正stream-copy未签收，已进KNOWN_ISSUES。不用请求值冒称实际音频复制。模拟回退独立于真实硬件。
7. 达到独立候选BuildTruth/正常入口、用户保护与文档；继承dirty不整包入commit，精确增量与冻结源另外保全。
