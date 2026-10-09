# 整理前的状态长文：只供追溯

> 保存日期：2026-10-09。下面是整理前状态页的全部正文，包含互相接替的旧状态。
> 当前结论请看[当前状态](../../PROJECT_STATE.md)。请勿把下方的“当前”“正在进行”当成现在的承诺。
> 迁移只调整 Markdown 相对链接以适应归档位置；内容判断和检查记录未重写。
> 原文件内容校验值（SHA-256）：`a5937b8bc1df353218fd6b2e04b6b2ca82fdd8152c8d0098e90c41adf7530f00`。

---

# 项目当前状态（唯一事实源）

**2026-10-08 七项反馈修复已整包接入日常入口，C/H仍有未签条件。** 原根2ByteASR.exe → dist真实GUI完成53项交互且双方自然exit0；源码/冻结候选同样53项。P0进入gap撤销源钟与退出asset_id两处根因已修；0/1/17/23/500/2000ms连续/尺标/回跳通过。当前194条恢复经任务版本校验的独立来源，混入邻句的上下文不能整段采用；组吸附、真实gap删除与撤销、Ctrl接缝事务、原生normal/max/full恢复已验证。23ms诊断gap按日志重建，当前保存原件本身无gap。

日常0.5.0 / `local-studio-seven-20261008`，build `2026-10-08T15:29:35Z`，Source `b9f80c54…cdf6be9`/1140，EXE `bcc49b85…a08f71b`；BuildTruth1121raw/597compiled零差异。旧17415文件整包逐SHA保持，79项原件核验无变化。最终7文件91项及来源补修23项通过；3条multisource旧断言在入口基线同样失败，不称全仓库全绿。6秒生产接缝导出/SRT/JSON共享14638ms，四PCM窗相关性>0.9996、偏移0ms。获准三次DeepSeek断句未得到有效新切分，已保留原文与失败范围；人工听审、真实任务栏鼠标恢复、额外DPI/多屏未签收，[计划仍active](../../exec-plans/active/2026-10-08-studio-seven-issue-repair.md)。详见[七项逐条交付、工程和回退](../../../releases/local-studio-seven-20261008/README.zh-CN.md)。

**2026-10-08 剪后双 FLV 秒级同步故障修复已接入日常入口。** [交付、新工程与完整验收](../../../releases/local-edited-flv-sync-20261008/README.zh-CN.md)。内容域入点曾直接寻址有PTS空洞的原片，导致两素材分别提前约15014ms/4011ms。识别与全部导出现在绑定预览同一逐源连续代理，v2缓存保留旧文件并验WAV SHA；21窗独立PCM误差+25.8/+20.8ms，无累积漂移。另实修先开深原片准备超时、代理路径未匹配asset导致跨源回跳seek被钳制。132项定向测试通过；旧159cue源码窗口59门，新API158cue源码59门，冻结MOSS207cue57门，原根启动器→dist实际GUI59门且双方自然exit0。两段真实720p60短片，音频独立核对；原包参考运动帧差50–83ms，静止匹配点133ms，未称零误差。

当前0.5.0/channel `local-edited-flv-sync-20261008`，build `2026-10-08T12:59:17Z`、source `0f255006…4a1263f`/1133、EXE `e93c6376…7ca26`；BuildTruth1114raw/592compiled零差异，旧程序整目录保留。两真实链均完成但DeepSeek校对total_timeout，报告degraded_success；22语音窗口为识别文本标识的独立内容参考，人工发音起点200ms验收、动画逐字高亮及真实推理并发GUI竞态尚未签收，故 [plan仍active](../../exec-plans/active/2026-10-08-edited-flv-recognition-sync.md)。首轮诊断隔离前导入误写两份配置，已保留现场、SHA门控恢复并修正脚本；最终原工程/原片/报告/配置均与取证SHA一致，追加日志不回滚。

## 2026-10-08 用户反馈修订已接入日常程序

原根2ByteASR.exe与原快捷方式继续启动dist/2ByteASR；日常完整程序已更新为0.5.0 / local-user-feedback-20261008 / 26684ecf dirty / 2026-10-08T07:48:58Z，Source8149fb8c…728fec /1130，EXEb907db7e…4e2da /17416文件。完整前版17405文件同盘保留，固定输入与验证见[本机交付与恢复](../../../releases/local-user-feedback-20261008/README.zh-CN.md)。没有改真实用户工程、reports、模型权重或配置；包包含当时共享工作区的现状，本轮commit仅精确差分。

修复最后一个工程（含失联卡片）删除后recent/index残留及旧扫描写回，尚未创建库目录显示空态；最小化恢复保留normal/max状态，最大化铺满可用屏幕。选择工具Alt拖动复制选中字幕/媒体（新ID、关联AV、样式/来源保留，一次undo）；时间轴新增“添加字幕”，在播放头新建并编辑；Ctrl字幕块中部左右拖动固定起点改变选中字幕终点，最短50ms，保留Ctrl点击多选。设置→存储与缓存→模型下载目录可选其他磁盘，新下载与断点临时文件跟随；保存/路径验证、占用阻止、重启读取/历史根发现沿用runtime_paths v1，现有模型保持原位置可用。

定向6文件47项通过；源码自然175%23门、受控Qt1.25严格播放头24门；独立冻结自然175%24门、原根launcher→实际新GUI受控1.25的24门通过，实际GUI PID208320/exit0，正常关闭。最大化/新增/空态截图已实际查看。提升后BuildTruth1111raw/590compiled/7inputs/8assets errors0；前后完整路径/大小清单与launcher SHA匹配。旧test_studio_timing两项失败在入口baseline逐字模块复跑一致，未声称全仓green。首源码IPC超时、空态失败及根driver过早按launcher退出返回的过程保留，最终根验证等待真实GUI退出。实际物理多屏/系统125%DPI、整套模型下载或迁移未验；模型持久化/历史发现由隔离测试核验。

## 2026-10-08 DiariZen / VibeVoice 已从当前日常版移除

按最新指令在 visual-refresh r6 最新源码上删 DiariZen v2、VibeVoice-ASR-Streaming 两家族入口、下载/准备与运行实现，未回退旧版。原根 `2ByteASR.exe` / 两shortcut不变，实际 `dist/2ByteASR` 完整更新为0.5.0 / `local-remove-optional-models-20261008` / c4096067 dirty / 2026-10-08T05:19:20Z，固定源f9dc601a…f01a /1125，EXEe4d79e9b…48c3 /17405文件。更新前真实最新r6是源fd90ae22…de958 / EXEb9caf928…50500（下方较早r5条目为历史），一份完整程序同盘备份保留，无权重/cache副本。[交付与恢复](../../../releases/local-remove-optional-models-20261008/README.zh-CN.md)。

四正式模型（两Vibe、Diari、专用WeSpeaker）42文件/23,309,207,436逻辑bytes及明确QA硬链接、四下载锁桶、两个专有runtime清理，三个活跃就绪回执和两注册项移除；其他模型/共享Python/cache、工程/术语/API配置保护SHA与其他registry entry相同。历史工程来源/时间/身份证据兼容、许可证及封存产物保留，当前退役说明纳入包；不改GPL历史分界、不发布/推送。

正常原根最终main31204、restart41708各24门/自然exit0/provider0，首页/工坊无两模型，原MOSS/FireRed/Qwen组合保持；实际用户profile另正常关闭且保护设置未变。BuildTruth1107raw/586compiled/7inputs/8assets errors0，专属PYZ/worker/vendor不提供。UI42/availability8/MOSS17/原生边界5及下载拒绝门通过；旧默认Qwen名、说话人折叠断言各1失败，未冒称全库绿。首R1验收器误点已选MOSS卡触发正常取消使用，仅隔离配置受影响；失败保留，R2修正动作后实测通过。新的ASR/视频导出/Mac/全矩阵未执行，公开许可未因移除两家族而宣告解决。

**2026-10-08 本地资料清理与归档完成。** 旧 releases 共54项目录/大文件同盘移入 `archive/local-cleanup-20261008/releases`，Git 跟踪的部分 README/证据保持原位置；[归档索引与恢复](../../../archive/local-cleanup-20261008/README.zh-CN.md)。tmp 保留的356,314文件逐内容去重为40,691份、7个ZIP共7.73GB，全部解压SHA通过，删除前变动门通过及恢复抽测SHA一致；4,178个可重建目录和55份与正式模型匹配的临时副本按清单清理。原archive的16,910份展开文件压缩保全，原五份唯一内容卷/恢复工具保持。共删除99个目标，C盘空闲前后增加约133.13GB（123.99GiB，含硬链接分配及同期后台写入差异）。正在使用的visual-refresh、isolated-tests、studio-workflow三个tmp目录和两份最新日常交付/回退树原位保留；根入口、日常EXE及直接恢复资料SHA保持，用户工程/reports/配置、正式模型、docs/reports/archive和远端发布未改。历史条目中的旧releases大文件路径如已归档，请按索引映射找回；资料整理不增加任何产品功能、许可或声学验收结论。

**2026-10-08 全应用视觉体系精修已接入本机日常入口。** 根入口 `2ByteASR.exe`（launcher SHA 不变）→ `dist/2ByteASR/2ByteASR.exe` 已整目录替换；[本机交付与恢复](../../../releases/local-visual-refresh-20261007/README.zh-CN.md)。0.5.0/channel `local-visual-refresh-20261007`，git `0a657d3ad2d003862c1c0139900515bdf8b45469`/dirty，构建 `2026-10-08T03:50:14Z`，Source `fa72b10d2391d8f3b26437d28c44140884fccb3114a1dd6808cf754d992daa4d`/1395，EXE `964428e53023852e675e2fcd738b23ce4d7d2c85d4a294f00032f65de8bbf334`（同轮更早的 5205f26f 版同盘移至交付目录 superseded/r4-5205f26f）。原日常（EXE a8c59497…4a43，Build b77d1dd+，17747 文件）同盘移入交付目录 previous-daily，附逐文件 SHA 清单与 `restore-daily.ps1`，未执行恢复。

只改界面外观与布局（ADR0094）：语义颜色角色与状态色分离、每主题独立伴色色卡（暗色低彩度）、两字面字重规则、公共控件最后一层；首页方案三卡身份色与素材就绪态；进度页真实回退状态（完成·有回退）、当前步骤焦点、任务动态一阶段一行；完成页结果着色、三主操作身份色、两折叠区默认折叠、只读字幕预览；工程库最近编辑卡居中与语义状态；Studio 工具栏/时间轴/说话人胶囊、工具面板样式页（预览舞台、预设行样式库、扁平属性行）、工具栏工程名省略；导出字幕视频页标题卡/单卡右栏/固定操作条；删除“字幕，出发！”启动弹窗。导出页复用的 mpv 原生窗口对容器创建顺序敏感（无父容器挂载会留下顶层边框偏移），导出页容器顺序保持原实现。识别模型、供应商路由、推理参数、字幕算法、工程/设置格式、用户字幕作品均未改。

验证：源码真实窗口（私有桌面、隔离 profile、真实 GE 任务回放）五主题、中/英/日、1366×768/1920×1080、Qt 受控 1.25/1.5 与本机自然 175%；冻结构建隔离 4 次与根入口隔离 4 次启动均正常关闭 exit0；无覆盖的真实用户配置启动一次显示新界面且用户 MOSS/FireRed/Qwen3 就绪状态保留，正常关闭 exit0。UI 定向 33 文件失败项与入口代码逐条一致（既有）。未验证：真实 Windows 125%/150% 系统缩放、带预览图的 AI 候选工作台、Mac、全仓库回归。已知：Studio 打开工程后最小约 1319×843；隔离 profile 无 Projects 目录时工程库显示读取失败长文本（既有）。

**2026-10-07 本机日常模型工坊更新完成。** 日常根入口 `C:\Users\12\Desktop\2ByteASR\2ByteASR.exe` / 原两shortcut→实际 `dist/2ByteASR/2ByteASR.exe` 已完整替换；不再只交付独立候选。[本机交付与恢复](../../../releases/local-model-workshop-daily-20261007/README.zh-CN.md)。Build ID `P9A-R7 2026-10-07 08:16:08 UTC git b77d1dd+`，git b77d1ddd6330c86e08377ce1645ccb5b11cc8924/dirty、Source `66a4d92022235499afd3a80e6fe14f52e7411ecca112f47505cce8bc960e84db`/1391、EXE `a8c59497ebb7cd86f2d0b630769f48bfc85301b39cc5de2811241a5bce464a43`。固定完整17153输入构建后SHA不变，固定源码同盘移到交付source-fixed后指纹不变；BuildTruth1374raw/590compiled/7inputs/8assets errors0。原旧日常17422文件单份完整backup、根launcher和两shortcut及R3 EXE/GPL声明保持。

Vibe/Diari直接共用既有ModelCard布局，无常驻版本下拉、许可横条或通栏按钮，无新模型假评分。Vibe一张家族卡，动作后570×500主题弹窗；取消不写配置、下载不切换、每版真实路径/就绪/卸载独立。技术说明映射真实developer/参数版本/10语言/来源和分层许可，空章隐藏，DiariNC/首次同意/About/第三方原文保留。新UI17、资料17、optional19、既有工坊17、存储独立卸载入口1项定向通过；既有技术自动测试40过4失败保留，不签全仓库回归。

正常原根冻结main72门/140.078s：launcher37008→GUI35444/job e816790e855d464ebb06c7770ddba66d，真实1.5B44604、稳定受管Python3.12.13、冻结workers脚本、固定revision4262…0853，单流5确认块含尾空块/session_complete；Fire37228/Qwen43852实际本轮，未观察MOSS主稿worker/call。12.01s输入保存3cue工程，Studio显式导出综合/S00两份SRT，各192B，文字及时间回读完全等当前工程；degraded_success，字级时间/文本/匿名身份待人工，不签声学质量。正常退出0后原根重启94540→GUI92628，50门/6.75s/exit0，1.5B选择与Home/工坊/组合/详情持久一致，重启无新推理。Diari独立开关保留主稿边界。实际用户无hook原根启动2112/exit0，MOSS+local Fire/Qwen及Qt主题/快捷键和识别settings SHA保留，Diari仍off/GUI许可回执未替用户创建；bootstrap仅更新程序/资源发现字段指向稳定日常目录，用户模型/工程/存储选择不变。42固定模型成员SHA后hardlink，物理权重复制0；稳定optional环境正式准备，main/MOSS旧有效环境保留。

7B文件/环境完成，正式一次资源guard BLOCKED，load/infer未执行，无静默换版或重试；声学真值、Mac、真实删除/重下权重、全仓库回归未执行。Remotion豁免拒绝、精确native材料和组合权利开放，AI功能保留；本轮不公开发行、不push、不改旧Setup/候选/A/B/C及GPL历史分界。R1/源码阶段harness字段、自动SRT假设和异步确认窗失败原件保留，不用于最终签收。单独外部正常用户检查误找50px辅助窗，精确主窗/准确自有PID正常关闭后再验通过，未强杀。

下列 R3 及更早“日常未替换”文字均是原轮次历史记录；最新本机入口以本节为准，公开发行状态仍分别记录。

**2026-10-07 统一集成候选 R3：本轮工程实测完成，公开发行仍阻塞。** 唯一入口为 [R3 EXE](../../../releases/local-unified-candidate-20261007-r3/2ByteASR/2ByteASR.exe)，[交付与分项状态](../../../releases/local-unified-candidate-20261007-r3/README.zh-CN.md)。Build ID `P9A-R7 2026-10-07 05:31:13 UTC git 152e712+`；运行源 `17e3672b19370dd346a4e53344695805bd4cf2b0df654cfea14639501338f680`/1389，完整固定输入17149，EXE `917a398ce4b2a0e3a00fa7cecf2b717c4fd6739a857688e66f7410e76e216bbe`。源码ZIP4ca08d2d…3b48a/canonical材料4ab39bef…b3d5e实物配对；27共享实际源码差异、A独有运行源0、MOSS AST/worker字节核对，显式本轮50路径和范围外2729项保留。没有用全部共享dirty充当本轮修改，未拼接二进制，未改日常、旧Setup、旧候选/封存材料或GPL历史分界。

同一223.296秒/SHA2bffbbbb…2367音频、all_dialogue、FireRed/Qwen本地开、云校对/AI断句关：源码A/冻结A各冷MOSS1/1/1、完整单上下文/8原生内部特征块/135原段、163cue且正文摘要0e1203d…abe18一致；B同一MOSS主稿缓存0/0/0，真实Diari105区间影响归属、141cue；C真实1.5B一次77原生连续块及尾部flush、MOSS0、133cue。随后host A155/B141/C131单列，B实际筛选135→135/匿名UNCONFIRMED保守全保留；C另一次原生会话筛选131→129，不能把133/131差归因准确率或全归因筛选。缓存A163/C133，主模型本轮调用0/空当前PID，辅助FireRed/Qwen按真实调用记录。全部degraded_success，封存工程审计219 PASS/0 FAIL/8声学身份NOT_EXECUTED；9组1323cue匿名听审human栏空。Vibe旧新65原生块文字差异，随机声学采样路径存在、未留RNG不能唯一归因；当前native Speaker0不证明声学分离正确。

四正式私有环境的底层Python/标准库及模型SHA现场核验，不复用其他候选venv；MAIN3.10.19，其余3.12.13。外置验证源码 recoverable 隔离期间，正常冻结Studio181/工坊43/完成页11检查全部PASS、各exit0/provider0，已查看实际截图。中文手改、说话人名色位置、保存重开、分轨SRT/JSON、木刻原样透明MOV三档缩放、真实60fps首尾128帧合成与编码取消通过；2.117s请求的视频量化时长128/60=2.133333s，GUI案例无音轨，音频原请求trim仅由CPU四例证明。三项同固定源production bridge模型worker取消PASS（不冒称冻结模型UI取消）；7B一次加载前守卫BLOCKED/load0/generate0/推理未执行。完整18628项隔离前后逐SHA恢复；相对prepare18548项只新增80pyc（78第三方、两个自有helper）、.git/index变化，1389运行源不变。首次LIVE别名采集与SystemRoot包装器NO_GUI_LAUNCHED失败原件保留，不补造PID、不改判旧R2三项FAIL。

完整实际验收866项/379372059B已逐SHA交付，排除权重/输入原视频/私人profile/凭据；原绝对证据指针原样，另有相对索引，未声称原审计器可脱离原源/模型路径移动执行。Remotion4.0.513所请求GPL下游特殊豁免REJECTED；准确原生构建材料和额外组合权利分别NOT_PROVIDED_UNRESOLVED。19包、31项native inventory（含metadata/独立Chrome/Node/FFmpeg）及源码/onedir/材料已核对，完整AI功能保留。木刻直接CDP/项目FFmpeg9的最小替代有实测；浏览器、编码器、GSAP及其他原生组件的构建/许可条件未全闭合，完整迁移待用户确认。7B下载完成/资源阻塞/未验证推理；声学真值与Mac未执行。工程通过不签许可或声学质量。

下列为保留的历史阶段记录；最新R3状态以本节与新候选回执为准。

**2026-10-07 最新现场：R2 实际三项阻塞，进入全新 R3 输入修订，不签 R2 整体通过。** 八组识别均已保存工程，严格审计170 PASS、2 FAIL、8声学质量 NOT_EXECUTED；FAIL为DiariZen、VibeVoice的host_priority分支未执行主播筛选，不能以settings已选中或字幕数不变宣称筛选通过。正常冻结Studio实际编辑/名字颜色位置/保存重开/分轨输出/透明MOV三档缩放已执行，但2.117s/60fps导出采样128帧而成片127帧，尾帧门FAIL；原argv确为2.117、不是UI范围吸附，不能放宽断言。两项修订在独立工作区提案，由主任务统一集成全新build-r3；固定R2/源码ZIP/材料原字节保持。实际Diari/小版加载后取消和小版首确认块后取消均PASS；7B一次正式加载前资源guard PASS证明资源BLOCKED、load0/infer0。旧cached-C审计把当前FireRed/Qwen PID误列历史；新纯封存v2严格确认primary小版0/MOSS0、辅助各1当前job，新/旧记录同时保留。以下R2基础成功是分项，不代表最终候选整体签收。

**2026-10-07 最新统一候选 R2：固定构建及同音频基础对照完成，剩余工程验收继续。** 新独立入口 `releases/local-unified-candidate-20261007-r2/2ByteASR/2ByteASR.exe`；0.5.0/channel `local-unified-candidate-20261007-r2`、git `68983d197fa3862cb41e21340906425dda59f3b8`/dirty、构建 `2026-10-06T19:11:48Z`，Source `176f01e9e51e002c40674415b13061f7a02b8d3ab8b14f5c3bc6553921f5a102`/1389，EXE `c21bbcaac942a5656519b47572e9568469afa03bbcfc10b3cf288e8532d8cff9`。四正式私有角色基座/标准库已现场核验：main3.10.19、MOSS/Diari/Vibe3.12.13，避免旧 system Python312 依赖。固定源码及冻结 A 冷运行各 MOSS1/1/1、8原生特征块、135原段、163最终cue及相同正文摘要；同稿 Diari真实105区间分析后保存141cue工程，旧断句 batch3阻塞已消除并将三批重叠来源保守保留为待审。Vibe小版实际一次77块原生连续会话/尾部收口、MOSS0、157cue；当前原生均Speaker0，不能宣称身份分离质量通过。上述均 degraded_success，字幕数量不作为准确率证据。

基础对照均同299,812,070B/223.296s音频，all_dialogue、本地FireRed/Qwen开、云校对/AI断句关。小版缓存复测实际主模型0、主稿cache hit；FireRed/Qwen辅助仍有本轮真实调用，旧审计误判另保留待v2收口。剩余cached-A/host_priority四项因会话权限切换中断一次，原r4 partial与锁保留，两次live CIM无残留后在全新r5继续。最终 frozen 正常Studio/工坊/完成页、取消及7B本轮guard尚待执行；公开许可/声学质量/Mac仍未签收。R2完整源与配对native增补已实际生成逐SHA审计，不更改固定输入、旧产物、日常或Setup。以下 R1 文字属于保留的失败过程，不代表最新 R2 状态。

**2026-10-07 统一候选实际阻塞已复现，进入第二次固定输入收口。** build-r1完整onedir与材料保留、不签收：源码/冻结MOSS冷运行均1/1/1、163最终cue与12个Qwen复核窗逐项一致，但同MOSS主稿的DiariZen真实身份分析后，本地断句批次3/14因“未保持来源正文”终态FAIL、未保存工程。独立optional venv的底层Python仍指向系统312，不能签脱离开发机通过；全新managed3.12准备另复现跨3.10 PYTHONHOME污染导致本地pyannote构建失败。当前在独立子任务工作区修订，下份使用全新build-r2，固定r1输入/旧候选不改。以下r1构建及源码窗口结果为阶段记录，不能扩大成全部集成验收。

**2026-10-07 统一候选收口进行中，新集成产物已构建、尚未签收。** build-r1固定Source `18a092a3703747b4182c42fc19db34671fbf48f23d48a74feb573538bb54d9a8`/1389、EXE `899aa1f63e36568480db505911ac5f2c527c5b03bb0eda1e4a3810668a7803a2`；0.5.0/local-unified-candidate-20261007、git51395624/dirty、2026-10-06T18:11:54Z。冻结一致性1372raw/588compiled/7inputs/8assets errors0；固定输入不再修改，新交付及外部验证副本正在逐SHA制作。A/B固定源码逐文件核对已完成，B没有遗漏A的MOSS调度实现。历史2cue首次差异来自不同Qwen输入合同；源码/冻结现共用float32-NPY/context/batch/tokens worker及完整回执，弱粒子替换保持未决。定向识别105项通过，视频帧范围预检修订22项相关回归通过。正常Studio源码r11共177门通过、exit0：中文人工修改、名称/颜色/实际位置拖动、保存重开、8份组合/分轨SRT+JSON、透明素材三档缩放合成、2.117s/60fps/128帧实际导出及编码中取消；完成页11门、模型工坊43门正常窗口通过。工坊旧qwen_api断言按真实替代provider保留有效配置验证，17项及6进程分类保护通过。独立同配置A/B/C识别与最终冻结窗口仍待执行，不能用源码窗口结果替代。

Remotion4.0.513 **所请求GPL下游特殊豁免已拒绝**；准确原生构建材料和额外组合权利分别未提供/未解决。实际源码、旧A/B载荷、锁/安装/模板/原生依赖/B材料清单见[组件审计](../../../licenses/REMOTION_DEPENDENCY_AUDIT.md)。新材料拟补既有25个Rust helper/93crate增补，只关闭实际交付缺项，不关闭精确构建或组合许可条件。生产AI特效功能保留；认可木刻v5原样直接CDP/FFmpeg最小验证已完成模块层验证，最终候选正常合成待验。新独立正式环境已准备，7B本轮全部SHA校验及当前GPU资源证明仍BLOCKED/0加载/0推理；Mac及人工听审继续未执行。日常dist/旧Setup/候选/封存A/B/C保持。

[完成计划](../../exec-plans/completed/2026-10-07-unified-candidate-release-blockers.md)记录本轮验收与发布阻塞；以下A/B签收是各自历史成果，不能代替本轮同源集成验证。

**2026-10-07 可选 DiariZen v2 / VibeVoice Streaming：源码及独立冻结候选工程验证通过，7B 资源阻塞、声学质量未签收。** 固定官方代码、1.5B/7B/v2 检查点及 WeSpeaker/PLDA；独立哈希环境与断网 worker，一个 VibeVoice 家族、版本独立目录/状态/任务/缓存。DiariZen 默认关闭，完整 CC-BY-NC-4.0/研究条款及 GPL 历史边界保持。只接受完全匹配主文字的真实 FireRed 字边界，其余保留原生块范围、unknown 概率和待审；全局身份/重叠/无可靠文字活动保留，不猜第三人文字。

源码 223.296 秒任务 154.650s/136cue；最终冻结实际完整任务 155.648s/150cue，VibeVoice 一次连续会话77块、DiariZen105原始区间；两次下游不同，不能当准确率或确定性证明。冻结剪后12秒任务两worker收到相同192000样本/PCM SHA，原工程不变；正常Studio名字/颜色/手动位置、真实cue重叠保存重开及8份SRT/JSON通过。中英日工坊版本按钮、About构建身份/分层许可/原文入口、首次取消确认实际正常窗口通过；加载中/首个真实块后取消均无残留worker。19项新集成与61项定向回归分别通过、不重叠累加；旧qwen_api工坊断言在before源码复现，通用完成页geometry审计仍失败另存，不称全仓库green。

7B完整17,359,817,208B权重SHA与58包环境通过；实际离线worker设备检查 **BLOCKED**：BF16参数最低17,348,043,714B > 总显存17,066,033,152B，未加载/未推理。Mac、单人/多人/相似音色/短插话/两三人重叠的人工标注质量与官方demo逐项比对 **UNTESTED**，不宣称身份漂移或文字漏识别改善。

新[独立候选](../../../releases/local-optional-models-20261007/2ByteASR/2ByteASR.exe)、[交付与分项证据](../../../releases/local-optional-models-20261007/README.zh-CN.md)；Source `7966a7bf…71b595`/1386、EXE `490d53b7…080cec`，0.5.0/local-optional-models-20261006，git ae119e5a…/dirty=true/2026-10-06T16:06:45Z。运行前后BuildTruth1369raw/586compiled/7inputs/8assets errors0。固定A和实际配对B、独立选择2885文件C均已生成，仅本地；没有新Setup/Mac产物、日常提升、旧封存覆盖或远端发布。正式组合许可与原生依赖对应源码缺口继续开放。见[完成计划](../../exec-plans/completed/2026-10-06-diarizen-vibevoice-streaming.md)、[模型许可](../../../licenses/optional-models/README.md)、[ADR0092](../../adr/0092-optional-model-workers-and-native-evidence.md)。

**2026-10-06 MOSS 整段上下文：源码及完整独立候选工程签收完成。** 单任务统一16k float32 PCM/完整NPY进入一次生成；旧180s/20s应用块、并行manifest及跨块合并不再用于新任务，官方内部特征块保留。实际源码223.296s/3572736样本为application/worker/generate=1/1/1、input2990/max5360/generated3197、EOS到223.11s、SDPA/bfloat16、135原段/4标签，最终163cue；18秒真实短片也通过。固定输入114工程回归及源码正常窗口七阶段/保存重开/名字颜色/10份SRT+JSON通过；未做身份/重叠人工标注，不宣称准确率改善。

新 `moss-full-context-v1` 缓存隔离旧块结果及依赖主稿/复核/断句，独立audio/VAD/FireRed/Qwen证据保留；不清空用户cache/工程。原生标签直接规范化、保留既有筛选与raw→internal映射、真实重叠；token上限/异常/解析尾部与VAD缺口需复核，OOM仅同输入有限重试、取消停止worker/旧任务写回。完整[本地候选](../../../releases/local-moss-full-context-20261006/2ByteASR-final/2ByteASR.exe)、[交付与限制](../../../releases/local-moss-full-context-20261006/README.zh-CN.md)、[完成计划](../../exec-plans/completed/2026-10-06-moss-full-context.md)。Source 1e652727…4269d/1101、EXE8e29cfb6…a9db1，BuildTruth1084raw/583compiled/7inputs/8assets errors0。当前日常/根入口仍是下文旧包，不冒称已替换。没有新模型、环境升级、云端音频上传或发布。

最终冻结原素材冷任务1/1/1、2990/5360/3197/EOS，MOSS132.641s、整条281.183s/163cue；缓存重跑0/0/0、空PID/无新token/0推理耗时，原指标只在source_execution。最终窗口7阶段/保存重开/名字颜色/10导出通过、provider0/exit0，原图已看；运行前后BuildTruth errors0。源码与首冻结原生135段完全同；独立下游2cue文字差异已留未判因对照，不能当质量改善。

**2026-10-06 当前最新日常：真实存储／当前48条术语／工具栏修复已整包提升**。正常[根2ByteASR.exe](../../../2ByteASR.exe)实际派生完整dist新GUI；[日常签收与回退](../../../releases/local-daily-real-repair-20261006/README.zh-CN.md)、[完成计划](../../exec-plans/completed/2026-10-06-daily-real-repair-promotion.md)。EXE3eb60e…f904、Source746f2a…4db1/1093、0.5.0/local-real-storage-glossary-toolbar-20261006，构建git4d9a15bb…/dirty=true/11:56:20Z保持，本次代码改动0、复用同一已验二进制。候选完整程序同盘移入dist，release固定源码/证据仍在，无额外新整包副本；旧当前日常17374文件/1948009658B保全到previous-daily，与本次提升前逐SHA保持，87ba指定回退及用户r4原PID219720会话保持。

新日常17373文件/1950400255B运行后全树SHA新增/删改0，BuildTruth1076raw/577compiled/7inputs/8assets errors0。根224388→daily112552，parent/image/创建时刻绑定，根与GUI自然exit0；正常实际48条只读副本的五入口/窄窗/恢复/交互195项通过/provider0，宽窄原图已查看，三主题整窗Qt取图限制继续保留。8项实际配置/库/凭据/工程/报告/launcher/回退SHA与mtime保持，真实RuntimePaths未变。前轮真实清理74.10GiB、五名称正常保存和整片输出继续承接原证据，不重跑ASR/API/编码；实际uv4.81GiB未授权/未执行、其他5关联待确认和既有短片码率等边界不因提升关闭。下方独立签收中的日常未提升/旧身份属于此前阶段，候选EXE链接已改为实际dist。

**2026-10-06 最新独立候选已签收：真实存储／48 条术语预览／时间轴工具栏**。完整入口为 [最终 EXE](../../../dist/2ByteASR/2ByteASR.exe)，[实际结果及限制](../../../releases/local-real-storage-glossary-toolbar-20261006/README.zh-CN.md)，[完成计划](../../exec-plans/completed/2026-10-06-real-storage-glossary-toolbar-repair.md)。批准的历史缓存实际删除 32,720 文件／10,204,468,789 B；35 份旧程序载荷实际删除 69,361,675,067 B，各个人配置保留，两集合共 74.10 GiB 逻辑大小。真实设置重绘后范围 7.21 GiB；未知、活动和 4.81 GiB uv 工具范围分别列出，实际 uv 未取得单独确认、未执行。日常 dist／根启动器、指定 87ba5389…回退及运行中的 r4 保持。

真实瓦罗兰特 r51 缺两条授权关联，首次源码正常窗口现场更新 r53、预览／应用／一次撤销重做／保存重开，当前 __d411 的 48 条工程完成 cue5/12/16/40/41 名称修改；独立 CHICHOO、原 ASR／时间／稳定 speaker／人工设计保持。最终包重开同一工程时正文已正确，本地建议／修改为 0、API 为 0，16 个组合及分轨字幕导出核对通过；5 条未确认关联继续显示。旧 e6 的一次 DeepSeek/deepseek-v4-pro 真实请求成功覆盖 48 条，9 个编辑被拒；不称质量全过，也不作为新包 live 证明。审阅发现候选跨 cue 坐标切片能实际改错 canonical，已绑定 processing ID 与当前 heard／完整 token 修补，13 个回归及相关 77 项通过。

工具栏根因是 Oct4 d8f26305… 重组丢 stretch、顶对齐和粗组拆分，未证完成页全局字号污染；五功能组居中、独立范围下一行，窄窗完整组换行及父布局 heightForWidth 恢复。相同逻辑尺寸／自然 DPR1.75 的旧新源码整窗对照保留；新包正常五入口、窄窗／恢复与交互通过。三主题仅 bar／range 原始像素通过，整窗 Qt 单色抓图限制保留。完整 67.653s 工程压制为 1080p60／4060 帧、视频 9645.381kbps（目标 10000），与补修前完整成片逐 SHA 相同；旧新相同 13s／5000 样本的 +15.33% 失败不回填成功。

0.5.0／local-real-storage-glossary-toolbar-20261006，Source `746f2a1efe406f448b32fca7b3366b8dbd5f730d4d8c7099399f0b639cc4fdb1` /1093、EXE `3eb60e876bd23399f1a0fa386898e939deb19e7eab8e43d6db9e242c5051f904`；构建 git 4d9a15bb…／dirty=true／2026-10-06T11:56:20Z。BuildTruth 1076 raw／577 compiled／7 inputs／8 assets 前后 errors0，整包 17,373 文件／1,950,400,255 B 运行前后新增／删改 0。最终正常术语39、工具栏195、真实只读存储19、完整媒体另存重定位清理45、完整压制95分别通过、退出0，不累加为准确率指标。模型175文件／15,131,368,427 B元数据与小项 SHA 保持；Main／MOSS 最小离线导入通过，未大权重推理，FireRedLLM 的11B非PE及已登记 Nemotron 缺解释器仍列已知问题。自有被替代 e6 重复源码／程序与两构建 work 共3,828,151,675逻辑B已回收，历史证据及两旧源码差异保留。没有重跑 ASR／发送音视频／提升日常／Setup／发布。

以下为历史签收，旧完整载荷有部分已按批准回收；实际存续身份以本轮 `reclaimed-build-index.json` 和保留回执为准，历史文字不代表现存入口。

**2026-10-06 最新独立候选：存储／模型永久删除／完成页／词库输入**：明确启动 [新完整EXE](../../../releases/local-storage-model-completion-input-20261006/2ByteASR/2ByteASR.exe)，[交付及整窗前后图](../../../releases/local-storage-model-completion-input-20261006/README.zh-CN.md)，[完成计划](../../exec-plans/completed/2026-10-06-storage-model-completion-input.md)。设置手动分类与登记缓存空闲自动维护、真正模型文件删除／占用重试／外部默认解除关联、UV官方维护／FLV原素材／有限overlay生命周期、完成面板包住正文与30/36/16逻辑px居中主卡、原库双字段及快捷批量解析均落实。真实用户高占用根只读；未知历史对象80项待确认，approved0，不把整个tmp清空。

最终新EXE设置12、FLV173、完成页自然DPR1.75与受控1.5各73/9整窗、词库两进程32/11、稳定目录打开73、已有工程交接播放65、原样设计三个13秒码率导出243项通过，provider0/GUI正常退出。源模型正常63、UV离线import、相关107/25/16/73/33定向通过，重叠不累加。3秒码率首轮-13.1%未过容差、既有r4/HEAD fixture失败、部分中文fallback与PrintWindow滚动限制保留；不称全仓库green或新ASR准确率改善。

0.5.0/local-storage-model-completion-input-20261006，Source `6fb7acaa494bbaa22e38ad78451d51d315ba7af2e3b302170224ed1cc86455f7` /1080、EXE `87ba53890e240fa9a8b886d17fbcef259039870366595e2b31a289ccce0a4e6d`；git b2d4b743/dirty=true/build_time2026-10-06T08:24:54Z。运行前后BuildTruth1063raw/570compiled/7inputs/8assets errors0；17360文件整树逐SHA新增/删改0，10指定原文件SHA保持。实际构建固定源码及一套包移入稳定release，同盘移动0释放；自有常规产物约3.87GiB保留，实际删除181784324逻辑B（含此前fixture），两个收尾整卷观察分列。错误稀疏fixture已精确删除但不计物理回收。没有新云端、完整ASR、大模型下载、Setup、日常提升或发布。下方r4为上一轮独立回退，日常身份保持7f22a024…208d。

**2026-10-06 上一轮独立候选（完整r4）**：明确入口为 [`releases/local-completion-glossary-context-20261006/2ByteASR-r4/2ByteASR.exe`](../../../releases/local-completion-glossary-context-20261006/2ByteASR-r4/2ByteASR.exe)，0.5.0/local-completion-glossary-context-20261006；Source `36a1a6d72f3b0f96dd2bba94aa0b1230fc2763de0bce82efc44a3882c04138b1` /1062、EXE `12a410f082dcaab08fb17c90c1bd141bcb0fc3bb1bf7651dba1b7537da27511c`，git3b0086eb/dirty=true/build_time2026-10-06T06:14:09Z。运行前后Build Truth1045raw/556compiled/7inputs/8assets errors0；迁移及全部运行后17340文件逐SHA完全一致，新增/删改0。r4第三人工名字差异/应用/撤销/四导出49项通过，10个指定原文件SHA保持。根launcher与日常dist保持下方3100be73…/7f22a024…身份，r2/r3是保留的中间完整包，r4没有覆盖日常、重建Setup或远端发布。见[本轮计划](../../exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)、[交付说明](../../../releases/local-completion-glossary-context-20261006/README.zh-CN.md)。

r4完成页自然DPR1.75与受控1.5两组共18张完整窗口通过逐图复核；默认真实4/6行摘要、详情、主动收起、窄窗、三语和resize保持已验。normalUI词库可见关联确认、未失焦草稿Save、启用、关闭和第二进程恢复均passed/exit0，隔离revision57/89有效词保持相同digest和数据库SHA。真实个人库仍revision51/162条mapping、只有独立CHICHOO，缺球球→CHIOCHOO与奥特曼→autumn；真实词库/设置SHA保持，没有偷偷补写或合并拼写，历史用户操作丢失环节仍未知。第三星星七号→Sable7Alias在最终r4经正常Studio差异/应用/undo/redo/保存/四导出49项通过（零ASR/AI），属人工编辑样本，不是ASR听出该名字的证据；沙箱首启动在单实例错误对话框超时，正常权限重验通过，失败记录保留。

新增授权2次Grok官方CLI/grok-4.7已用完，总应用调用12次：r4首请求total_timeout/57fallback，第二次正常Studio文字复核成功覆盖57当前cue、引用50原ASR证据，实际发送revision57场景及v13提示词、0fallback，保留9条待审、2项拒绝、AI采纳0项；无新ASR/断句/联网，不能称全质量通过或准确率提升。0建议回执仅在dialog及审计证据中，正常Save不注入新的review metadata。该全程driver后续点击隐藏“选择文件夹”失败，原passed=false保留，云端阶段与导出阶段分别签收；独立离线partial delivery在同一r4的正常Studio/四格式/13秒视频/保存/布局117门通过，真实57cue正文连续性及原数据保护通过。r4相对r3仅验收守卫优先消费已有typed ProviderSnapshot并等待截图的审计文件改变，产品源码一致，不称产品配置缺陷修复。

此前r2真实冷Home三本地模型完成、cache hits=[]、277.693s、50处理记录→57保存cue，本地6处名称保留canonical及原昵称发音span，已进入Studio/四格式/真实13秒视频；nickname规范化不归为声学纠错。原Home可选疑似词越界触发v12整批repair、第二请求超时、50fallback及AI断句预算门禁降级仍是失败。v13坏可选元数据局部隔离有定向回归，但本次成功云端返回的可选跨度有效，不能称实测了坏跨度分支。同条件旧/新文字+断句一对仍属v12：旧6请求189.111s、新2请求164.851s，减12.83%，两分支50/50无fallback且正文/边界通过；新校对本身更慢，仅一次对照，不宣称稳定提速或准确率改善。156项指定回归通过，cue_boundary_ownership两个fixture缺cue_controller在精确HEAD复现，既存失败分列。

**当前最新日常（2026-10-06，两轮候选联合提升）**：根 `2ByteASR.exe` 实际转发新完整 `dist/2ByteASR`，上一完成页/目标码率及保留五项修订与本轮识别身份/交接/布局/别名/预算修订一起纳入。两份封存源码与当前1047输入核对、17关键文件/5共享方法字节保持，本次产品代码改动0，复用已验完整候选。Source3100be73…165e4 /1047，EXE7f22a024…208d，0.5.0/local-recognition-correctness-20261006；Build Truth1030raw/546compiled/7inputs/8assets errors0。候选完成1378/控件155/全片95，实际root识别117/完成1382/取消重试263门，自有parent/image、root与GUI退出均0/provider0。完整159.4秒10000→10327.760753kbps，与上一候选成片逐SHA相同；根原ref打开真实57cue/67.653s并实际压制。新17325文件全树一致，旧17361文件完整previous-daily逐SHA保全，原件25/根launcher保持。无新ASR/LLM/Setup/发布；Grok4.7、同质量云端性能和原听审/平台限制保持，不因提升关闭。[日常入口与签收/回退](../../../releases/local-daily-integration-20261006/README.zh-CN.md)、[已完成整合计划](../../exec-plans/completed/2026-10-06-daily-candidate-integration.md)。

**2026-10-06 识别正确性独立候选已验，云端对照待外部条件**：独立job/project/exactref修同名继承10926ms裁入点；来源交接排除FireRed搜索padding，旧工程显式预览/undo；等高槽复用、人工/关键帧保护；confirmed本地alias及昵称span落实、召回缺口诚实；可选联网45s共享预算、受保护批次和任务内型号拒绝抑制。异步waveform不再把67653扩成67664ms，FireRed/Qwen显式UTF8、Qwen记录器窄修。第三真实cold run三个本地模型完成，57cue、6目标别名替换、无cache hit；文件149.283s/driver196.340s，但当前官方CLI/ACP不能选择grok-4.7，不能算632.483s同质量提速，原远端实际型号也未知。原86词快照没有球球/奥特曼映射；两目标用隔离正常UI确认快照验证，不改个人词库。源码/冻结正常窗口各117门/20图/2实际压制帧，原ref→真实57条对象、67.653s/AV入点0、播放/seek/undo/save、四格式及15–28秒MP4通过；原件SHA保持。0.5.0/local-recognition-correctness-20261006，Source3100be73…165e4 /1047，EXE7f22a024…208d；前/运行后BuildTruth errors0。日常入口未替换，无新Setup/远端发布；云端同质量与真人声学听审未验，目录查询自动审批拒绝后未绕过。[候选/实测/截图](../../../releases/local-recognition-correctness-20261006/README.zh-CN.md)、[活计划](../../exec-plans/active/2026-10-06-recognition-identity-timing-terms-performance.md)。

**当前独立候选（2026-10-06签收，完成页宽幅与视频目标码率）**：完成页常见主体87.85% viewport宽、导航下28逻辑px、正常字号、主次左右边缘差0，三语/普通/最大/窄窗及受控Qt DPR1/1.25/1.5、自然Windows实际1.75已正常入口验。真实洛克较新autosave62cue/9人工改字，候选完整159.4秒/1080p60/9564帧，目标10000→视频10327.760753kbps（+3.2776%）、音频194.491612/容器10535.050，包独立统计/全片解码/同帧ROI与正常参考一致。推荐质量原先覆盖可见target，实际旧任务CRF20且无-b:v；现在未失焦提交、可见码控规范化、队列冻结和所有后端实际日志/包测量共用。software/auto各三目标、普通ASS无音频、透明Remotion、混音/取消重试/同名SHA都真实执行；16驱动组及运行后BuildTruth通过。0.5.0/local-completion-bitrate-20261005，Source `9b280f95f950fcc328c2ec5d6e596a7c4ee0eb7252afbc57402e0b0415db981e` /1039，EXE `0fc95ae2cb5d01d234d36ec71841ec5263ec2def0bae8354fdbe28270547c760`，未覆盖日常。Native/static AV图请求copy均实际AAC192k，相关7分支与before相同，实际stream-copy未签收；物理系统100/125/150、真人IME、GPU/并行分段未验。无新ASR/LLM/Setup/发布/push。见[完成计划](../../exec-plans/completed/2026-10-05-completion-width-video-bitrate.md)、[候选与全部证据](../../../releases/local-completion-bitrate-20261005/README.zh-CN.md)。

**保留的五项修订（与上述候选同包验收）**：持久初始布局/人工坐标优先、稳定ID单身份改名、模型别名/真实词钟逐cue覆盖、术语有界裁决和当前域映射保持。115定向/37交叉、source NEW48-r3 61+3及service-r9 63通过；最终六组67/67/67/30/279/67，各UI另3实际面板、两生产视频全解码，无新推理。原22/37/38提案映射当前20/35/36，CHICHOO人工改字保持。首术语QA目录guard拒绝保留，随后仅复制已核字节同一回执到owned namespace、重绑派生plan路径，候选未改。新16原件逐SHA保持；旧49为48原样+1有6项外部人工增量/unexplained0，不回滚。早期repo startup-trace追加/源码setup-marker时间刷新例外明示，后续trace都tmp/QA禁共享marker刷新。见[完成计划](../../exec-plans/completed/2026-10-05-overlap-names-evidence-terminology.md)、[原五项证据](../../../releases/local-five-fixes-20261005/README.zh-CN.md)。

**当前最新日常（2026-10-05，完成页次级按钮对称与完整主体垂直平衡）**：根 `2ByteASR.exe` 正常转发完整新版daily；0.5.0/local-completion-symmetry-20261005，Source SHA `99cbef662fc3405e80eecef94497006c5070cf8253e8a57646eb7ab218720c34` /1027，EXE SHA `f359c940b48cec5c58dea3a44a61e023dd40ad2b85671def4472aee7265e4e73`。本轮仅完成页布局与audit等待起算；业务三层状态、识别/缓存/重试/保存/导出及原功能连接保持。

三次级按钮统一272×50、8圆角、24横距，三列864宽，三语矩形精确不变；窄窗同尺寸单列、四操作对称2×2。主次64，内部块距12；summary+folds+cards+secondary完整主体外侧stretch4:5，去除内部弹性洞。实际root DPR1.75普通主体中心49.1667%/top74/bottom162→86减少46.91%，最大化中心47.7444%/top213/bottom362→261减少27.90%。高DPI实际DPR2.625，普通center49.6069%/bottom99→51，最大化center49.3243%/bottom129→68。

仅主卡45%–58%的旧视觉门按用户新目标换为完整主体46%–50%及同尺寸底空减少，业务门保持；三个视觉表达式替换分别涉及主体center、主次64和四操作2×2。audit数字等待从next步骤完成后的after_step起算，限验收模块；前轮异常因果未确证，不声称本轮已经定位该失败。

28定向回归通过，六组source/候选/实际root各1225门、自然exit0/provider0；两个BuildTruth 1010原文件/532模块/7构建输入/8资源 errors0，17305文件候选→daily全树同；旧17305文件整包保全。5586新基线严格保护：5584保持、2产品预期更新、diagnostic append0；原报告/工程/配置/词库/登录/用户图保持。31记录/32字幕/6采纳/0回退、error0 warning1 review10保持，未重跑ASR/API或外部图审。agy审美skill保持前轮已移除，本轮删除0，普通CLI/provider未动。产品覆盖ZIP1027成员CRC/逐SHA闭合，复建依赖保全的完整source ZIP；原dirty正文和精确增量继续保全。

[本轮整窗图/身份/实测/保护](../../../releases/local-completion-symmetry-20261005/README.zh-CN.md)；[本轮计划](../../exec-plans/completed/2026-10-05-completion-symmetry-balance.md)。上轮版式与证据原文继续保留，不改写历史。


**上轮日常（2026-10-05，完成页版式统一与agy审美skill移除）**：根 `2ByteASR.exe` 正常转发完整新版 `dist/2ByteASR`，0.5.0/local-completion-layout-20261005；Source SHA `4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48` /1027，EXE SHA `7247493fcacd4a650a286f3cf3c1baa955197713eaf8424b55a4f3c7e31d397c`。本轮只改完成页：主圆角12/小圆角8、两fold各通栏且独立收起、主次40px留白与24px横向间距/窄窗逐行居中。识别、分项状态、缓存、重试、保存、导出逻辑保持；原31记录/32字幕/6采纳/0回退与error0 warning1 review10保持。

28项定向行为回归通过，source/候选/实际root普通与额外倍率各1119门通过；本机root DPR1.75/2.625，root+准确自有GUI自然exit0、provider0。两Build Truth 1010原文件/532模块/7构建输入/8资源 errors0，17305文件候选→daily全树相同；旧17305文件整包保全于`releases/local-completion-layout-20261005/previous-daily/2ByteASR`。5586新基线严格保护：5584保持、2产品预期更新、diagnostic append0，用户原件/登录/配置保持。

唯一repo agy审美skill已删除，两个全局skills目录无副本，活动流程/ADR明确取消旧图审要求；普通CLI/provider保持，历史评审证据不改。安全组件`9df3ca0b`、流程文档`11173bff`分块提交，原dirty UI/audit四文件准确增量保全；固定产品源码ZIP1027成员CRC/逐SHA通过，重建依赖采用保留的上轮完整source ZIP。本轮无新ASR/API/外部图审、Setup或远端发布，不扩张为新业务修复；文本适配结论限定完成页，既有长文件名省略与全局顶栏保持。

首轮root高DPI英文收起矩形门曾失败，同一未改EXE第二轮1119原门全通过；失败整窗图与静态audit等待起算风险均保留，因果和持续UI缺陷未证明，本轮未修审计时序。

[本轮交付/整页前后图/身份与保护](../../../releases/local-completion-layout-20261005/README.zh-CN.md)；[本轮计划](../../exec-plans/completed/2026-10-05-completion-layout-balance.md)。下文旧轮身份、版式与未完成事项继续保留。


**上轮日常（2026-10-05，完成页与 DeepSeek 状态，最终 r2 已闭环）**：根 `2ByteASR.exe` 实际正常转发完整新版 `dist/2ByteASR`，0.5.0/local-completion-status-20261005；Source SHA `6db8c2bb3968e52571116ca85b6c62d97f22c56228e1a59e88205209fa5dd36c` /1027 输入，EXE SHA `4d762ec19bdc904cfc7489760ddbab8582cc341c75cf714b83bf01dbf65cb943`。候选/日常 Build Truth 1010 原文件/532 模块/7 构建输入/8 主题资源零差异；17305 文件/1945975515 bytes 与候选全树 SHA 一致。原旧日常17350文件与 r1 中间整包完整保全，根 launcher SHA53772f41…c525 保持。构建时 git f77e6d02、dirty=true，完整源指纹与封存源共同保全本轮所有代码。

唯一基线是本轮2026-10-04 23:33:59 DeepSeek/deepseek-v4-pro报告。确认根因：history将可选domain_term_search_failed升级error1、覆盖degraded_success；成功文字缓存又被嵌套术语失败判fallback。共享recognition_outcome使完成页/历史/详情/报告摘要一致：核心完成、文字校对完成31记录/0回退、32cue、6处采纳、156.424秒；搜索unsupported且未执行、已核验0/未核验31记录。原error0 warning1 review10保持，11是问题项而非11条错误字幕；尾段覆盖、说话人及阅读/时长问题继续人工检查。

结果摘要→并排默认收起任务/日志→有限宽度等权三卡（导出、Studio、完成返回）→居中次操作。完成页全部分支/菜单移除压制，Studio视频导出保持；返回显式主页、不要求SRT、脏/恢复工程先实际保存验证，失败常驻。原处理ID/报告路径同步多素材与重试目标。本地确认词库独立可用，可选搜索前置能力检查，默认关闭、不加持久settings字段；成功文字缓存不依赖搜索状态。失败文字/搜索分别按原范围/冻结快照进入Studio差异预览，人工保护、取消、过期和单undo通过，不重跑ASR或自动应用。

125个去重定向回归通过；最终source/候选/实际root普通与额外scale1.5分别371门通过，相同覆盖不累加。实际root launcher与自有正确dist GUI均OSexit0、provider0。正常DPR1.75中心57.50%/最大化46.99%，DPR2.625为55.82%/53.30%；窄窗自然滚动、三语实际译文/键盘/折叠三轮/全窗截图、组合及四轨SRT/正确Studio/保存返回通过。真实31成功文字cache write+hit六门通过，无ASR/API调用。

5586固定保护项：5583相同、2项预期产品更新；原报告/工程/人工字幕/配置/词库/密钥/登录SHA保持。仅仓库reports/startup-trace.jsonl前期诊断追加28901bytes/221行，旧前缀SHA保持；strict originals_unchanged=false单列，后续trace全隔离tmp。原grouped child缓存用例before同样失败；审计副本普通Save第19条end35717→35600ms的既有归一化单列，原工程不改。不声明全仓库测试绿、逐字正确或声部恢复；未改用户数据契约、未Setup/远端发布。既有dirty修改保全，仅安全隔离里程碑提交，精确increments与固定source封存。产品源码/构建依赖ZIP17632允许成员CRC/逐SHA通过，排除1历史响应与15运行缓存，原封存文件保持。

[本轮交付/整窗前后图/身份/证据](../../../releases/local-completion-status-20261005/README.zh-CN.md)；[完成计划](../../exec-plans/completed/2026-10-04-completion-status-search.md)；[ADR0086](../../adr/0086-recognition-outcomes-and-optional-search.md)。**下文各轮旧日常身份、旧任务事实与未完成事项继续保留，不覆盖本段当前日常身份。**


**上轮日常（2026-10-04，本轮洛克工程／原生说话人与Studio剪辑，已闭环）**：根`2ByteASR.exe`正常转发新`dist/2ByteASR`，0.5.0/local-studio-workflow-20261004；SourceSHA `deb63de8524ab5f689930365f97aaf73671edc57d33b411c8e04c13bab5614d3`/1023输入，EXE `b648bca7d74432b982efbd5619fd5b6c701db18a2268e3eefb8f0e3b47591833`。候选/日常BuildTruth1006原文件/529模块/7构建输入/8资源零差异；新17301文件/1945841989bytes、旧17288文件/2087904169bytes提升前后全SHA相同，旧整包保全`releases/local-studio-workflow-20261004/previous-daily/2ByteASR`，启动器字节保持。

新主ASR原生身份策略移除旧独立第四角色/两行；MOSS只运行主转写此次，不另跑speaker、不强换其它ASR，手改方案标本地化custom。原生/人工组织/export互独立，旧人工工程不重分轨。本轮洛克103cue缓存实为一位S01；另用本机短对话新MOSS9行/2身份与洛克5cue/1身份，经实际合块/断句/保存/分轨保持。不是此前瓦罗兰特数据或缺失叠话恢复结论。

实例audio graph统一输出许可，禁用V1不以底稿补V2空档、linkedA2同步范围，独立BGM自身状态；独立cue工程时间幂等迁移、source_archive/ASR完整保留、Q/W半开范围一次AV+caption事务，字幕自己锁/跟随。持久实线多选、A/Shift离屏整片、组移动/真实Esc、可改绑视频Ctrl+D/音频Ctrl+Shift+D，保存转场对象共用preview/export曲线及合法source handles。

最终source/frozen/root四工作流同场景各28/43/36/43项通过；每组实际root+GUI OSexit0，GUI image新dist且身份一致。根PCM空段0bytes、成片gapRMS0/BGM2047.4975，equal-power成片38400采样与preview最大误差0；实际mpv视频中点127/0/127与8秒成片7点、冷重开首单caption/SRT/原件副本通过。自然DPR1.75/放大3.0625工具条0相交、窄cue边框2px。103cue副本同SHA源码正常窗口补测17项通过：全视图79/局部19真实列表选择一致、zoom/scroll保持；全input-to-paint p95/max26.82/41.74ms、局部20.42/74.78ms，raw interval含截图等待，非任意大工程FPS。

定向native83/audio76/caption unique127/tools45通过并保留原始日志；4退役Nemotron/MAI旧测试、5release_hygiene基线问题仍失败，不称全套green。原工程/媒体从本轮原始SHA保持；启动器/配置/profile/secret/词库从提升前到全部根审计及补测SHA保持，共16件。2个source ZIP CRC/16580文件解包SHA通过，dirty代码固定源及精确increments共同保全，本轮只提交可安全隔离增量。未重跑整296秒ASR、新云复核、Setup或远端发布，未改全局关联；agy截图外传被自动审批拒绝后已本地读图验收。

[本轮交付与操作/成片证据](../../../releases/local-studio-workflow-20261004/README.zh-CN.md)；[完成计划](../../exec-plans/completed/2026-10-04-studio-native-speakers-ripple-tools.md)；[ADR0085](../../adr/0085-native-identities-independent-timeline-output.md)。**下文旧轮日常SHA/Setup/活动计划仅代表相应历史任务，不覆盖本段当前日常身份；其中未完成叠话/许可/安装事项继续保留。**


**最新本轮（2026-10-04，真实入口/JSON/模型/准确率，最终r5已更新日常和本地Setup，开放项保留）**：当前根启动器启动完整 `dist/2ByteASR`，0.5.0/local-real-use-20261004，SourceSHA `1ed7e508f7d52503c1f8eea44989027828fce1d937e59c34823a5255edd4789d`、EXE `275ee603e8992380099402487219176139d253f50dc4ff0b33483688b8415d79`；1008输入/991原文件/524模块/7构建输入/8资源，候选及日常BuildTruth零差异。17286分发文件/1945655605bytes提升前后全SHA相同，旧日常及r1/r2中间配对产物完整保留；后生2个webpack缓存另列。Setup SHA `3f89233507f90dde722e1b439a3633a932b333cbfc861e750228280fa963f53c`，实际AUDIT安装54.047s/升级63.906s/卸载2.953s及正常GUI均0，分发文件与真实daily一致，配置/词库/用户哨兵和真实registry保持。

统一external router修复running实例把`.2byteproj`送素材入口；持久启动页/显式文件优先/library延迟发现，生产Save/Discard/Cancel、损坏/版本/缺素材保留及启动中队列已验。r5候选cold/saved55950各44门，最终根当前UserChoice44门、真正GUI和launcher0，注册表0写；独立源码ZIP16562成员CRC/16561文件及1008输入校验、正常源码GUI44门/退出0后再SHA通过。实际ShellExecute不等同Explorer鼠标双击。根argv4组16门，专门实体source/frozen各17门及16回归有据，不累加。

AG/Grok/现有HTTP中文业务JSON正常连接成功；AG2cue native66.140s、HTTP2cue2.641s各0回退。原35句r1冻结Grok4.7 native schema/单low/1请求70.641s，35成功/0回退，3条S0pp建议入预览后取消；新ASR31整段41.390s/0回退。最终r5七AI文件逐SHA相同、llm_config仅4个ASR函数变化，不能冒称又发r5线上请求。Grok权威success后终态清理实际CLI1/GUI0，早期超时等失败保留。

Nemotron活注册/专属runner/worker/下载/安装/独立speaker页移除，历史NEMO与MOSS/云端原生身份兼容。后台永久卸载含真实Win32占用partial/retry、链接/共享/硬链接/历史.bin归属、未知文件保护。cloud最终60回归、中英日正常38/42/42门通过；最终r5主工坊/多尺寸设置337项通过、0下载/推理/付费。云端Qwen仅3.1 Filetrans，精确旧默认迁移/合法host-workspace-key保持/unknown部署不擅改，本地Qwen3/FA保留。全新Filetrans task36506f56…7.116s，canonical3/weight2/context40/零alias，14行/4speaker到56.19s；仍柏林/SOP/折、0原生重叠行。MAI2.1无当前服务商映射依据，明确待配置。

AAC真实音轨56.2133125s、HEVC画面约55.0667s、metadata60.160含预滚。仅当前epoch实际decodedPCM接管既有尾时钟，真实held帧与CaptionScene发布才READY，音频/时间不stretch。source104门/87相关回归/自然暂停恢复、生产四短导出通过；r5保存55.950冷首图实际末句、完整GUI60.160s请求21.137s到可用，独立全解码3610帧/60.166667s、7新图的三重叠pair/尾句/末端清空通过，56.5s后PCM全零。r2旧cue35首图失败保留，被r5独立实景关闭；ASS30fps/AVTB既有量化不改。

唯一36cue工程SHA `16ae1bfca117f856442d47c68a13c2091db94389a30d66946adf71ffce11bbf0`，9旧文本变化+1原生尾句，6SRT精确一致；5专名来源user_confirmed，普通词“汇合”由Filetrans/新FireRed/连续语境支持，Qwen3仍“回合”分列。最终27成员清单SHA/bytes全匹配，49文本无新增凭据/签名/私有URL，1历史custom.base_url官方性未知保留人工复核。无WER/CER/全部听校或漏失声部恢复宣称。

保护历史SHA32/33一致：现存9历史原路径与15保全副本正确，5历史源路径当前缺失但留存副本匹配；视频/密钥/登录/CLI保持。真实settings历史acaea…→运行期间d68c…，初始保护仍FAIL；337隔离/保存路由/退出时间不支持越界写，实际writer及原字段差异无法确认、无exactbefore可安全恢复，保留当前值。最终根入口当前设置before/after一致。字体离屏溢出、2个旧factory-spy、部分timecode叠绘/dirtySave黑客户区截图限制不当成已修。

活动计划：[真实使用修订](../../exec-plans/active/2026-10-04-real-use-entry-json-models-accuracy.md)；[完整交付与证据](../../../releases/local-real-use-20261004/README.zh-CN.md)。缺失第二声部、MAI新版映射、真实Explorer鼠标双击、全局安装关联及完整第三方对应源码/签名仍开放。用户禁止提交/远端发布，本轮未commit或发布。**下文为之前各轮历史证据，旧日常身份/35成功20超时等不代表本轮最终身份。**

最新续验（2026-10-04，完成页与当前35条真实链）：现场同名报告已为Grok/grok-4.7＋Nemotron任务8089…，31处理段拆35cue；原AI15成功/16超时回退、联网31已核验，旧32cue/联网失败仅为历史。当前两处sop/Sop已加载、召回、发送S0pp，漏改发生在超时首批，工程→四轨24/4/3/4完全一致。新增共享TermResolver规范权威、旧人工confirmed兼容保护、完成页连续失败清统计/目录与工程载入错误常驻提示；真实用户库rev46三规范已正确，本轮不改用户库。

现有Grok有限3次外部文本提交：全35预览两批为15成功/20超时回退/0建议（passed=false）；单独选中cue12/16一次20.88秒成功，最终为“要终结比赛了S0pp”“S0pp这个多杀”。81规范词/零错词答案别名，折/So未听音。源码正常Studio只回放这两条实测preview，取消/人工过期/撤销重做/保存重开/五SRT一致，GUI0/模型0；独立UUID f582666f…的35cue副本再经实际根日常入口打开导出，root0/GUI0，只改2/保留33、原ASR/时间/说话人保持。原CLI auth/config私有复制结束删除且原SHA保持；早先隔离登录2次失败未派发，不算外部成功。

最新日常0.5.0/local-completion-current-20261004，SourceSHA a583d48f362947728e7ff9fa05c679fb3c0d1a8056de73c52b937e61c7b6c615、EXE a5dc9e8d3faca241cfcb52313bcef3441822833cd7f10b0f2e37caefb28c4628；BuildTruth1004输入/987原文件/519模块零差异。候选DPR2.625、实际根DPR1.75宽窄/状态/三卡callback通过后整体换入dist/2ByteASR，旧整包在releases/local-completion-current-20261004/previous-daily/2ByteASR，根启动器保持。14原件最终SHA未变；[前后图、阶段/调用证据与独立工程五SRT](../../../releases/local-completion-current-20261004/README.zh-CN.md)。全35首批超时、折/So原音、新整段ASR、60秒压制与重叠漏字仍未验；前一重叠活动plan仍保持开放。安全组件92d96377已提交，UI/core依赖既存dirty基线，精确增量与不可变源保全，不整体暂存。见[本轮计划](../../exec-plans/completed/2026-10-04-completion-current-chain-followup.md)。

当前任务（2026-10-04，瓦罗兰特人名与重叠短发言，部分闭环）：有界S0pp安全准入已修，用户确认的Zhe/S0pp进入独立32cue副本，人工保护与原31段ASR证据分列。源码正常Studio入口93项原生检查通过、GUI退出0、provider调用0；10/12/12.45/13.7秒实际mpv合成图及HWND图、已有双cue显示、保存重开、合并及四轨SRT文本一致。副本新增cue/时间/说话人变更均0，尚未补回缺失第二声部；冻结候选和根日常入口也各通过93项同场景检查，实际根/GUI均exit0（重复覆盖不累加）。见[源码验收](../../../tmp/valorant-overlap-20261004/studio-source-r3/result.json)、[副本准备](../../../tmp/valorant-overlap-20261004/corrected-copy-prep-r1/preparation-receipt.json)。

最早缺口在原MOSS主骨架：10秒无第二声部独立行，12秒原区间串行；host_filter未删标签，桌面32条与工程一致。5种本地ASR完成35个短窗/分离输入，另2个无文字提示的MOSS声学参考拼接，共37个ASR输入job；Nemotron对实际56.2133125秒统一音频完成一次独立活动推理。12秒双匿名通道在≥.5连续11.52–12.53秒、≥.75连续11.69–12.51秒，与新MOSS窄窗.93秒重叠相互支持，但文字及原身份归属未可靠建立；10秒未可靠检出原S03参考关联通道，此结果不证明用户描述女性声音不存在。“对/哇”不作为补回第二声部采纳，未猜写字幕。原音/模型/用户数据保持，活动计划仍active，缺失重叠恢复未完成。见[逐阶段保全](../../../tmp/valorant-overlap-20261004/raw-stage-audit-r1/raw-stage-audit.json)、[最终证据](../../../tmp/valorant-overlap-20261004/overlap-final-evidence-r1.md)、[完成计划](../../exec-plans/active/2026-10-04-valorant-overlap-and-names.md)。

日常已提升0.5.0/local-valorant-overlap-review-20261004，SourceSHA ff1e449113d8d2397e2ca1b7cc1b7bf6ba3d8bd6419f93bde85302f8b6ac2aa8、EXE SHA 8fef1c74c356844d2001ba4aa747c61344c2c00d1823a3d619ef4e65e4052d37；BuildTruth 1004输入/987原文件/519编译模块零差异。新日常17283文件/1945516263bytes提升前后SHA相同；完整旧包17330文件保留在releases/local-valorant-overlap-20261004/previous-daily/2ByteASR。原桌面4SRT、原工程及3报告共8份逐SHA保持，未覆盖用户库/配置；交付请打开[新校正副本与五SRT](../../../releases/local-valorant-overlap-20261004/README.zh-CN.md)。97项相关回归通过，既有grouped子缓存失败在精确before同样复现，未宣称全套绿。真实37个本地ASR输入与一次Nemotron活动推理不等于文本API或联网搜索；本轮文本供应商调用0，短ID实际原提案只离线回放。限定安全门与实际native验收已提交1ea65780；缺失两段原文仍未可靠恢复，计划保持active。


当前任务（2026-10-04，瓦罗兰特全部31条重核验）：复用保全31段与现有DeepSeek/deepseek-v4-pro，两次真实HTTP200/SSE逐条checked_ids覆盖31、0fallback；5条选手名重新采纳，用户整句确认segment8为“S0pp还在往里走”，另按官网/实际回放标志/FireRed修正万事达卡及同场FUT/JDG大小写。最终独立32cue副本修正9cue＝AI5＋human1＋公开专名审阅3（8段）；两处模型安全拒绝原receipt保持，公开编辑不算模型采纳或听音。14公开来源与1实际帧检查独立于原生unsupported_search31/verified0；折/Zhe、回合/汇合、劣势/猎手等仍待原音。本轮无新ASR、供应商切换、全局so别名或源码修改。

实际根日常入口32项原生检查通过，人工4cue保护、预览/取消/过期/一次撤销重做、保存重开、合并及四轨SRT解析与精确文本一致；root与GUI exit0。31→32原文owner/span逐项验证、结构/schema/原ASR保持，9cue字戳为派生映射；模型原完整SSE/答案已按内容SHA纠正并行采集编号关联，原回执不改。原11工程/报告/SRT、当前用户词库/配置/加密凭据及日常EXE保持；日常仍local-completion-centered-20261004/SourceSHAd4e3b6b5…f508/EXE337030dc…ad83，不重建Setup或远端发布。计划里程碑718545b1；[工程/五SRT/逐条表与证据](../../../releases/local-valorant-all31-20261004/README.zh-CN.md)、[完成计划](../../exec-plans/completed/2026-10-04-valorant-all31-reverify.md)。下方仅查选手/比赛与So未知的前轮范围由本条更新。

当前任务（2026-10-04，完成页按钮居中与公开资料）：按当前词库重新校对/更多操作组成紧凑中心组，独立左右等权区域保证与打开字幕工作台中卡中心一致；窄窗分三行、中心居中/返回右对齐。11项定向Qt测试及源码、冻结正常/放大、实际根日常入口各51项原生检查通过（相同覆盖不累加），宽/窄中心delta0；根与子GUIexit0，保全真实终态回放，无新ASR或AI请求。日常0.5.0/local-completion-centered-20261004，SourceSHAd4e3b6b5fd9946b4c20497a1843be4b3b2362823cf5f1104f879583a1fd8f508、EXE337030dc50158ccba91d4df8433b16c4f5146d103e46913b33d5df4c2581ad83；BuildTruth1002输入/985原文件/518编译模块零差异。完整上一包保留releases/local-completion-centered-20261004/previous-daily/2ByteASR，根启动器和用户数据保持；布局组件提交0bde6081，本轮准确脏基线增量与不可变源另存。

公开核验按用户确认仅选手/比赛：官方B站回放确认2026-09-27 JDG对FUT及图一亚海悬城，Riot赛事/可信VLR具体比赛交叉确认A组首轮JDG0–2FUT；VLR身份确认BerLIN張柏霖/JDG/7857、s0pp Efe Tur/FUT/39357、zhe牛哲/JDG/49476，S0pp中0为数字。站点小写s0pp/zhe与用户规范S0pp/Zhe分列，后者保持；没有新增别名/用户库写入/把31条改为联网已核验，折/So原音仍未知。10直接来源/原文SHA/读取限制/未应用候选与日常原生图见[本地交付](../../../releases/local-completion-centered-20261004/README.zh-CN.md)、[完成计划](../../exec-plans/completed/2026-10-04-completion-center-webcheck.md)。

当前任务（2026-10-04，完成页与瓦罗兰特真实链）：生产PySide6完成页已重排并更新日常dist/2ByteASR，0.5.0/local-completion-valorant-20261004；根启动器保持，实际根入口与子GUI均exit0。主题accent等权三卡、窄窗中间省略、状态维度/31处理记录与32最终字幕、独立初始折叠/惰性日志、更多菜单及真实操作通过源码/冻结/日常原生验证；常规DPR1.75、放大2.625。完成页为保全真实终态回放，成功/失败/取消/多文件结构另记，未冒称新ASR。self-canonical重输大小写不再被casefold忽略，用户明确BerLIN/S0pp/Zhe三记录已原子修正rev43→46，其余157映射/81目标及库保持。

实际31原ASR与正常Studio32cue按钮分别2次现有DeepSeek/deepseek-v4-pro HTTP200（共4次，81规范/零答案别名、0fallback）：Borlin及Sop/sop五处修正为BerLIN/S0pp；模型另7项不安全建议保留原文并待审，折/So未听音确认。完整Latin候选/op边界与确认ID安全准入已修，真实return/accepted/rejected分列；旧快照缓存复用、新大小写/别名使校对失效而ASR签名不变。Studio新文字job固定原始稿/词库/模型、预览版本围栏、运行互斥及单次撤销/lineage；保存重开及合并/四轨SRT一致。第一31段请求精确全文漏采，保留解析/SHA/usage；第二UI请求完整SSE留存，不追加修日志请求。

BuildTruth1002输入/985原文件/518编译模块零差异，SourceSHA0b242a9f698f1258331b9e492811471731ec1decf0e9de51b50d16d02782b771，EXE SHA f78e44749010669233adadd9bf93c2b42f472f74bc6c4d0496764f7b65235ece。完整旧日常保留releases/local-completion-valorant-20261004/previous-daily/2ByteASR，交付含原始/校正工程与SRT/原生前后图/阶段证据。源/冻结/日常Studio取消/人工过期/保存重开与导出均通过；冻结与日常只回放真实回复0调用。未新整段ASR、60秒成片压制、原音人工确认或联网核验；既有grouped缓存、FakeButton/日志进程、隔离managed-main缺失夹具失败不宣称全套绿。原工程/SRT保持；无配置/登录/模型清理、schema改变、Setup重建或远端发布。新增组件提交85ec22e8，既存脏工作区保持，本轮补丁与不可变源码另存。见[完成计划](../../exec-plans/completed/2026-10-03-completion-valorant-real-chain.md)、[本地交付](../../../releases/local-completion-valorant-20261004/README.zh-CN.md)。


当前任务（2026-10-03，真实语境、保守数字与完整建库）：本轮增量已逐SHA备份回写，日常dist/2ByteASR提升为0.5.0/local-context-numbers-library-20261003。固定启用词库按当前/邻句和独立ASR召回候选，实际请求预算、参考状态、采纳/拒绝与最终可查；确认映射和Latin/0保护继续本地执行。共享数字策略保留口语中文1–9、规范明确≥10/小数/%/比例、保护约数/成语/确认词与重复；来源恢复可追溯，关闭不运行，旧工程不自动改写。缓存与provider身份固定recall-v3/numeric-conservative-v2/polish-context-v4。

真实洛克任务固定85规范词/1029参考，13条原ASR及相关候选经官方DeepSeek生产校对HTTP200/SSE：8条修正、5条保留、0fallback，仪式巨像/炽心勇狮/深蓝鲸/岚鸟实际采用，仍为reference；未将工程手改计为AI成果。全部74条未发现已登记错别名实际漏命中，缺词和短错写仍有限制；派生词戳不声称新声学测量。正常完整建库按钮真实2次DeepSeek请求51.3秒，124原始候选→38已有→0新增，诚实partial；首批86全部过滤的旧逐行原因未留，无法恢复。最终修复主题/形状契约/逐行原因/累计候选/零应用门，实际官网缓存2保留、屋瓦2拒绝及最终状态以0网络回放验证；未追加真实模型调用。公开接口实际端点/响应模型/thinking参数/usage/最后活动如实记录，本次thinking关闭且无推理字段，第三方不假设官方能力。

最终354不同测试实例353通过/1既有分批断句子缓存失败，无跳过。源码、冻结和日常根入口分别69项GUI+新进程恢复5项、13条真实结果副本预览/重开/四格式导出34项、建库发送前失败计数/零应用11项通过（同场景重复不相加）。原根启动器与准确日常子GUI退出0；两项并行监控漏记子进程的超时记录保留，后逐项通过。Build Truth992输入/975原文件/512编译模块零差异；SourceSHA bc0dbbb27895f2b5a5e919ae7a71d3187512da752e7e346ae22530472888190a，EXE SHA34e548b537ff3f32f1c347adc34857a13667105bbe2a5f4035bdcdf7ba5e470e。完整17078文件/1943947759bytes提升前后逐SHA一致。旧日常完整保留releases/local-context-numbers-library-20261003/previous-daily/2ByteASR；用户数据、模型、登录不写，未重跑整段ASR、升级Grok、重建Setup或远端发布。交付在C:/Users/12/Documents/Codex/2026-10-03/new-chat/outputs/2ByteASR-语境数字建库修复；见[完成计划](../../exec-plans/completed/2026-10-03-context-numbers-full-library.md)。


当前任务（2026-10-03，术语实际生效与 CLI 诊断）：已将当前脏工作区的相关增量逐 SHA 备份并回写，日常 dist/2ByteASR 已提升为 0.5.0/local-terminology-cli-fix-20261003。词库创建/改名通知、稳定 ID、多库与保存开关恢复贯通；规范词大小写/0 原样，确认别名本地执行，任务固定 ID/修订/内容。Studio「批量替换→应用术语库」逐项预览、一次撤销、过期工程/文本拒绝，派生词戳不升级为声学精确时间。Grok 实际路径 C:/Users/12/.grok/bin/grok.exe、版本 1.0.5，真实最小请求收到 426，当次服务端要求至少 1.0.13（应用按响应动态解析最低版本），2.797 秒终止/0 重试；未升级或改登录。安装/凭据依据/真实请求状态分列，更新需用户确认目标且与业务/探测互斥。AI saved/draft/task 使用生产角色快照解析。

源码、冻结候选和日常根启动器分别 69/69/69 项实际 GUI 检查，每个另有新进程恢复 5 项、正常退出；覆盖生成媒体的实际预览、保存重开、TXT/SRT/ASS/JSON 合并与分轨输出。178 项扩展相关回归通过，1 项既有分批断句缓存测试在未改原源码同样失败，不宣称全套通过。未做新整段 ASR 推理或升级后 Grok 成功测试。Build Truth 986 输入、原文件和编译模块零差异；EXE SHA 41b2b4893e0575ba6da1f7ff581145524b6b22f4e132dc400ad1c0446029b58b，SourceSHA a5f3e52796e819243260dc8edf38530d6a81a18874d0e43fae4d827aa01cab9e。完整旧日常包在 releases/local-terminology-cli-fix-20261003/previous-daily/2ByteASR；用户词库/工程/登录/模型原数据保持，未远端发布。交付在 C:/Users/12/Documents/Codex/2026-10-03/new-chat/outputs/2ByteASR-修复交付；见[完成计划](../../exec-plans/completed/2026-10-03-terminology-cli-effective-chain.md)。

当前任务（2026-10-03，Setup上传与首页）：已按用户授权将空工程修复版Windows Setup（远端2ByteASR-Setup-0.5.0-fix-20261003.exe，asset607662418）和Mac arm64 DMG（asset607668245）上传到原0.5.0 Release401637986；服务端大小/SHA与已验收文件一致，独立207bytes校验表asset607671507实际下载逐字节相同。最终8附件，原5附件ID/名称/大小/digest/label保持，另一Release/private/draft/prerelease保持。main仅中文README追加e17d415d8d4308d29cb19044074a60ebf890a220（父f8053faf），首页平台状态段删除，Mac15+/arm64/签名与未验范围归入必要条件，下载步骤改为Setup/DMG；准确blob2345896a回读一致，本地另有图标/架构链接保持。Release正文下载表与旧源码原配对身份更新并回读相同；无重构建、CI或预算变化。见[远端上传回执](../../../releases/0.5.0-blank-project-setup-20261003/github-release-evidence/verification.json)、[完成计划](../../exec-plans/completed/2026-10-03-setup-release-readme.md)。

当前任务（2026-10-03，双平台安装包）：空工程修复版0.5.0的Windows Setup与Mac arm64 DMG已本地交付并核验实际文件SHA。Windows Setup1,004,739,914bytes/SHA981d62c8…cdf1ea，17,067载荷、真实隔离安装、36项空工程GUI、BuildTruth及实际卸载通过，日常17,118文件和用户数据保持。Mac准确source/workflow10e2615652fe6395972329df6699364608cb66b0的单场原生CI37109978524严格success（17m27s）；DMG520,628,566bytes/SHA2c3d8a19…3aeaf，DMG安装副本36项空工程及完整18,739条内容/权限/链接回读通过，同载荷ZIP搬移副本的CPU主流程/重启/12秒360帧成片、真帧/硬件通过；152原生定向回归通过/2平台跳过。两个官方ZIP/137成员CRC/SHA、135选入文件及DMG传输全核验，Mac15+/Apple Silicon/ad hoc未公证边界保持。总verification passed=true，未发布Release或改预算；证据见[本地交付](../../../releases/0.5.0-blank-project-setup-20261003/README.zh-CN.md)、[完成计划](../../exec-plans/completed/2026-10-03-blank-project-windows-macos-setup.md)。

当前任务（2026-10-03）：新建空工程“建立时间轴”阶段 Fraction(0, 0) 已修复并更新日常 dist/2ByteASR（0.5.0/local-blank-project-fix-20261003）。零时长 identity 占位段保留，不计算仿射除法；原工程与 schema 不变。49项定向离屏回归通过，正常源码入口、最终冻结候选、根启动器各36项实际 GUI 检查通过（同一覆盖，不相加），新建/保存重开/连续新建/既存空工程均 ready，供应商调用0；根GUI和子进程正常exit0。17,067文件/1,943,603,708字节提升前后全SHA一致，Build Truth981输入/964原文件/502编译模块/7构建输入/8资源零差异。EXE SHAac814b9e…4b5ff，SourceSHA75f9d61c…42e73；完整上一日常包保存在releases/0.5.0-blank-project-fix-20261003/previous-daily/2ByteASR。证据与恢复说明见[本地交付](../../../releases/0.5.0-blank-project-fix-20261003/README.zh-CN.md)、[完成计划](../../exec-plans/completed/2026-10-03-blank-project-fraction.md)。未重做Setup或远端发布。

当前任务（2026-10-02）：按用户授权将工程36修复版提升为日常入口，根 EXE/BAT 与两个开始菜单入口均使用 dist/2ByteASR，版本0.5.0/channel local-project36-repair-20261002。17,260文件提升前后及清理后逐SHA相同，Build Truth零差异；根入口在清理前后各17项真实GUI编辑检查通过，原生字幕与编辑卡正确。原dist/tmp的92个旧顶层目标已清除；有用材料按原路径归档，268,731条保留记录/35,741独立ZIP内容/45既有发行文件全SHA及CRC校验通过，恢复工具实测通过。完整上一日常包、23文件原VM备份与被Windows占用的测试字体残留分别保留；过期临时安装登记导出后清除，正式工程/模型/配置不改。位置与恢复方法见[本地归档](../../../releases/local-archives/2026-10-02-dist-tmp/README.zh-CN.md)，过程见[完成计划](../../exec-plans/completed/2026-10-02-daily-entry-dist-tmp-cleanup.md)。

当前任务（2026-10-02）：工程36两项故障已修复并验收。E将mapped素材时钟按活动剪辑段转换为工程时间，07:19.400由错误cue180「你别当」恢复为cue130「到底现在是什么情况啊」；静态字幕使用FFmpeg9文件filtergraph与短PNG路径，179字幕启动命令由超限降至约4.3K字符。46相关回归通过，源码/新冻结EXE各20实际GUI检查通过；两路2560×1440/30fps、AAC、621.466667秒/18644帧整片完整解码且SHA相同，原识别工程SHA不变。Build Truth 962原文件/501编译模块/7构建输入/8资源零差异。本地[修复版Setup](../../../releases/0.5.0-project36-repair-20261002/README.zh-CN.md) SHA14ddfaee…67cae已生成，未另做Setup安装后验收或VM，不覆盖旧发布/用户数据；见[完成计划](../../exec-plans/completed/2026-10-02-project36-edit-export.md)。

当前任务（2026-10-02）：0.5.0草稿附件整理已完成。原private仓库/Release401637986的draft及prerelease保持；26原附件全部长期私有备份复验。两个程序原ID/名称/URL/字节/SHA不变，仅简化label；24开发材料原归档完整保存在Application-Sources（1305573341bytes，3原归档）和ThirdParty-Sources（1283106353bytes，21原材料），逐成员SHA/CRC及服务端大小/digest通过后仅删除24被替代旧附件。最终5个附件：两个程序、两个源码材料包、SHA256SUMS.txt（418bytes）。正文顶部清楚两程序入口，包内INDEX/DEVELOPER_NOTES保留B/Mac实际cfe9b13d/有限C区别、许可/NOTICE/补丁/来源及既有材料缺口。test.2与其他Release、main/refs、原开发HEAD/index均保持；无CI、邮件、编译、GPL更改或Publish。最终证据与正文：[整理交付](../../../releases/0.5.0-draft-consolidated-20261002/evidence/final-verification.json)，[完成计划](../../exec-plans/completed/2026-10-02-release-asset-consolidation.md)。

> 下方26附件为整理前历史快照，当前附件清单以上方及服务端最终回验为准。

当前任务（2026-10-02）：进入0.5.0首次公开准备。Windows修复及Mac首轮CPU主流程已结项，本轮无新CI/AI/模型硬件验证，不恢复Docker/VM，不查询授权邮件。原private仓库main已普通追加为 f8053faf8353eae14e54b148cd3be2fee4a2bbee（单父fbc02c51，2489文件blob全回验）；准确最新C e61ac5f9，程序/锁/GPL/演示字节保持，9份必要平台/产品文档同步，原开发HEAD/index不动。About/14Topics/真实演示URL实际应用；旧pushCI暂停后恢复，87Actions/31artifacts没有新run。专用0.5.0Release草稿401637986保存，draft/prerelease均true，正式v0.5.0tag未创建；26件4078888257bytes授权私有附件已全部上传，名称/大小/服务端SHA256逐本地匹配，零覆盖。test.2草稿两附件保持；v0.1.5已删Release不重复，旧tag仍在。长期私有备份 C:/Users/12/2ByteASR-Private-Archives/first-public-0.5.0-20261002 已恢复Git/fsck并逐SHA验证，87日志及31官方digest产物齐全，177文件/11191294405bytes，无缺口；旧v0.1.5档案10项复验通过。拟公开C单根 b9368835c3e77a6c340fdbec02131e683adddac4 /2487文件仅本地，旧历史和refs/Actions未删除，不改变可见性/Publish。Windows与Mac完整包各有具体第三方组合权利及对应源码缺口；Mac compositor自身实际包含GPL/FDK配置，不因CPU成功放行，也不影响独立C。停止等邮件不是额外授权。2026-10-03最少公开对象动作/逐平台依据及源码先公开备用在 [最终清单](../../../releases/first-public-0.5.0-20261002/SATURDAY_CHECKLIST.zh-CN.md)；[本轮计划](../../exec-plans/completed/2026-10-02-first-public-0.5.0.md)。

> 下方是上一轮Mac验收等历史快照；其中main/Release/Actions/邮箱前置说法不覆盖本轮当前状态。

当前任务（2026-10-02 07:27 UTC）：按用户“直到验证成功或实际新增计费10USD”授权，续测三场后取得原生CPU主流程成功，已停止新增CI。最终run36975908980/attempt1/job110739579529，workflow与准确私有source同cfe9b13dafa7c4aa068034a7a9fd9fcf601c6f1b。真实arm64.app/固定full媒体/动态库/ad hoc签名、Unicode解压搬移及两路脱离源码/venv/Homebrew PATH启动、冷GUI SenseVoice/FunASR1.4.1、无密钥Home真实中文非缓存推理、Studio中文编辑/两剪切/undo-redo/保存重开、四种实际字幕按钮/解析时间轴说话人、12秒360帧含中文字幕和AAC视频全解码、正常退出后另一新媒体正式推理/原runtime模型不变全部通过。实际Studio ready/cut-before/cut-after/reopened四处decoded与composed彩色画面通过，composed0.641113/0.647949/0.648682/0.617432，原生整窗图可见视频及中文。生产字幕变换层透明Source擦除Qt共享backing store已定位并仅Qt分支修正，Windows原mpv清空保持；避开winId单独不足的第二场反证保留。89原生通过2平台跳过；根及准确冻结90通过1跳过。真实ZIP485597331bytes/SHA256643070ba92ae46233e5a802963b2c9723606cec0cd97f926ef738bf7c1236b94已CI归档，三场应用/诊断全部下载，官方digest/成员SHA/大小/内部.app CRC通过；最终122项/501350142bytes及18733.app ZIP成员。有限C2480载荷/2483成员、8更新0新增0移除、139链接/范围/CRC/成员SHA通过；ZIP139322378bytes/SHA256e61ac5f93c7a7380e51b2081aa5d1d2501b5efd02af32dd16cc8224469225e36，准确原blob审阅6035f89f逐2480份相符；原r5C保持。结束账单1725.7/2000included，gross10.37全折扣，应付0有滞后；三场未结算计算毛额保守2.418USD，加现存未来存储0.03882<10。账号/仓库Actions10USD StopYes，其他0预算保持。main fbc02c51/私有可见性/旧CI/Release/原开发HEAD/index保持，零云端AI、不重打Windows、不恢复Docker/VM。真实结果、独立私有bundle及有限范围C交接在releases/0.5.0-macos-continuation-20261002-r6/HANDOFF.md；完整私有历史/品牌/样本/应用不自动公开。见[本轮计划](../../exec-plans/completed/2026-10-02-macos-worker-runtime.md)与[Mac分层状态](../../deployment/macos-validation.zh-CN.md)。整模型MPS、物理IME、人工听感与长任务未验。

> **历史快照：r5五场封存。** 当前任务（2026-10-02 06:05 UTC）：新增五次/最多10美元测试全部执行且封存，均attempt1/严格failure。第四场36969434185/source与workflowb407cae9：真.app472759515bytes/SHA20a97ca2…03e39，Unicode搬移两路启动、冷GUI SenseVoice、首页无密钥实际中文推理、Studio就绪/中文编辑两剪切撤销重做保存重开、ASS/JSON/SRT/TXT实际按钮及时间轴回读、正常重启后新媒体非缓存推理通过；短视频实际失败No such filter ass，后续视频解码未执行，Studio截图主预览黑色尚未验明，不宣称完整音画通过。第五場36971433917/source与workflow6bab5e71在媒体前门因新解析器误拒绝FFmpeg9两列滤镜输出失败，无.app及模型/Studio运行。官方ffmpeg-full瓶/keg/receipt和FFmpeg执行取证完整，本地解析回放已修正85pass/1skip，未推送未新原生验。四份应用/五份回执与可信私有bundle独立保留；五槽已用完不自动第六次。结束账单1322.7/2000included、应付0、仓库10USD/账号0USD StopYes未改；main/原开发HEAD/index不变，零云端AI、不重打Windows、不公开发布。见[活计划](../../exec-plans/completed/2026-10-02-macos-worker-runtime.md)、[分层真实状态](../../deployment/macos-validation.zh-CN.md)及releases/0.5.0-macos-studio-20261002-r5/HANDOFF.md。 有限C增量已本地封存：2480载荷/2483ZIP成员、16变化/3新增/0移除，139链接与CRC/成员SHA通过；ZIP139317636bytes/SHAce4d8db1…52cfe，原blob审阅f532bf2c逐件一致，内部完整source61ee0118未推送未原生构建。

> **历史快照：两次worker原生CI结束状态。** 当前任务（2026-10-02）：两次新授权Mac原生CI已结束，均attempt1、严格failure。最新36960889684/source与workflow ce3f9ff58da7f9c6353e7ebd61ff3e6d6fe46952：真实.app归档、arm64/动态库/ad hoc签名、Unicode解压搬移及两路最小PATH启动通过；GUI冷准备SenseVoice实际ready与独立首页真实中文CPU推理/保存工程通过。安装、登记、正式worker均同一venv入口/FunASR1.4.1；原生反事实证明resolve后基础Python没有该包，但旧run缺身份，不能断言历史唯一根因。Studio进入等待90秒超时，准备子阶段未留充分证据；编辑/剪切/撤销重做/保存重开/四字幕按钮/短视频导出未执行，主流程未完成。正常退出重启后的同媒体短任务通过，runtime/model文件与登记完全相同、无override/重下载；实际命中ASR缓存，非第二次新推理。Windows130通过1跳过、冻结128通过1跳过2明确fixture排除；最新Mac原生72通过2平台跳过，早期真实POSIX6通过。两个新槽已用完，无第三场。账单结束观察744/2000min、应付$0、预算$0 StopYes、存储0/0.5GB取整(7%)。新CI ZIP472754080bytes/SHA8a88b57947bc132b3dbd0b51fb7c27b18f9e6a4d9422f833bfe79ccb4df979b8，独立r4目录保留，不公开。所有旧五份及首场产物/完整私有备份保留。main/原开发HEAD/index不变，零云端AI。见[活计划](../../exec-plans/completed/2026-10-02-macos-worker-runtime.md)与releases/0.5.0-macos-native-20261002-r4/HANDOFF.md；下方均为历史快照。
> **历史快照：2026-10-02 Mac真实.app已交付，搬移启动通过，模型加载仍失败。** 五次追加原生CI均已实际结束、attempt1。最新run36893768101/source与workflow同61ccea07e22ba8434030a2561779da801b4ad7c4：固定官方媒体取得/安装身份、真实arm64.app、外部动态库/ad hoc签名、Unicode解压搬移以及搬移后二进制与LaunchServices两路最小PATH正常启动均通过。真实ZIP472740506bytes/SHA860d351369eec2583d7b89387d50a4304310176fe5dd7c4185d736f1f7914cd6先归档保留；独立Qt QVideoSink真帧/字幕/焦点/快捷键/倍速/EOF、VideoToolbox25帧无软件fallback与原生61回归/2平台跳过通过。GUI冷准备已安装CPU依赖并校验单一SenseVoice五文件，正式加载worker却报No module named funasr，模型准备失败；中文Home识别/Studio编辑剪切保存重开/实际字幕按钮及短视频未执行，整个job严格failure。MPS可用与tensor通过不说明整模型MPS已验。本机准确冻结源码62通过1跳过单列。旧四次失败各有真实包/回执，不移植结果。两个追加加后三个授权槽已全部使用；每次免费额度/$0 Stop复核，结束显示310/2000分钟、Actions应付0、存储0/0.5GB取整，预算仍0StopYes。main fbc02c51、原开发HEAD/index保持，四次必要普通追加后旧push CI恢复active，Release/私有可见性及Windows repair保持。完整私有输入/品牌/样本/新refs/应用不自动属于有限C，尚无公开安装包。持久证据见releases/0.5.0-macos-native-20261001-r3/HANDOFF.md；本轮有界工作交接不表示Mac产品全流程完成。 五份真实app/诊断已全部下载，对照GitHub digest、ZIP CRC、成员SHA/大小及.app真实入口通过。新有限C2474载荷/2477成员，139290624bytes/SHAc53c124107bcc71639f73751124b674287c6f2dcd59960b60458f26a9e5b7069，12更新/1新增/0移除、139链接及CRC/成员SHA通过；审阅8e400608d564601d9319ebe7e41e42c2cf3d73fd与2474原blob逐件相符。C仍是范围候选，完整私有应用/历史公开未放行。

> **历史快照：2026-10-01 Mac媒体第二次原生尝试结束，当次无.app。** 本轮新授权run36882470527/attempt1/job110437431360，专用分支工作流与源码固定d41b3359985d6bc5e82f55b96dbf316b30a30a08，macOS15.7.9 arm64/Python3.10.11。媒体准备在固定core前因runner原目录的rustup.rb修改/额外openssl@1.1.rb被过严干净检查拒绝；媒体取得/安装、CPU运行库、Node/Chromium、PyInstaller、搬移、模型/Studio/硬件均未执行。四件诊断9135bytes与Actions ZIP11056bytes/SHA398b709c…76cd8已逐SHA保全。随后必要目录隔离修订已普通追加为私有分支e132fda98f284928771e8a7c2e3bf6f77773d275：先独立取得锁定官方core，完整保留/成功失败恢复runner原tap，不删除无关keg；归档/keg/receipt/PATH/执行摘要与架构检查、准确路径打包仍严格。原9.0.2_0/0.41.0_10两官方bottle实际下载SHA相同；仅增加core0211e9c2/两公式SHA，非latest。24定向和新完整私有快照55通过1跳过仅本机验证，e132未原生执行；Qt slot警告保留。首次同镜像core为Sept7 a7496e08、NO_AUTO_UPDATE=1，旧定义符合9.0.1_1/0.41.0_9；首次API缓存未保存，缓存单因未确证。main fbc02c51保持，旧push CI已恢复active，只新增一次run、无重跑/LLM/模型下载/Release/可见性变化。原开发HEAD/index、Windows repair/Setup、Docker退场保持。新有限C2473载荷/2476成员、ZIPaf4fc2c2…dd8367b，10变化3新增0移除，139链接/CRC/成员SHA与本地审阅931c21e0逐件原blob通过；内部品牌/样本/完整私有refs不属于C许可范围。持久交接在releases/0.5.0-macos-media-20261001-r2/HANDOFF.md。本轮一次授权已用完，新的原生验收需新授权与新额度复核；真实app/搬移/GUI流程目标尚未实现。

> **历史快照：2026-10-01 Docker产品线撤下；Mac首次CI尚未生成.app。** 13件专用输入从当前入口/发行/C退出，62原归档对象含成功历史回执，75件完整私有备份逐SHA长期保存在`C:/Users/12/2ByteASR-Private-Archives/docker-retirement-20261001`；第三方Dockerfile/媒体配方及桌面共用模型链保留。Mac工坊固定uv/Python/pip/CPU wheel自举、会话密钥、Application Support/Finder/frozen子进程、Qt StandardKey与QVideoSink真帧内嵌已实现，Windowsmpv及repair无密钥/剪切成果保持；Windowsheaded28项和56定向测试不能代替Mac。唯一CI36875057224/attempt1固定私有源码596bc062，macOS15.7.9 arm64/Python3.10.11依赖与导入通过，38回归通过2跳过；FFmpeg9.0.1_1/mpv0.41.0_9与锁9.0.2_0/revision10不符，PyInstaller前失败，无.app/安装ZIP/DMG，B—E及实际硬件编码未执行。MPS可用/tensor通过，整模型和人工/长任务未验。真实回执artifact11168791260/ZIP566f3849…edd32与日志已保全；之后本地媒体安装前门/早期输入回执9测试通过，未推送或原生重跑。远端仍private/main fbc02c51只追加手动workflow，专用分支596bc062/新增run与artifact单列，旧CI已恢复，不自动纳入有限C或旧历史公开许可。WindowsSetup7355387e…ba01f9与旧C920998d5…f4e8d0保持，VM/Docker追加路线停止、无新云端LLM。新版有限C已封装：2470载荷/2473条目，ZIP009d96a0…192ff，36变化/15新增/13移除；139入口链接与CRC/成员SHA通过，审阅f6ff6863逐件原始来源Git blob相同、实际CI仍596bc062。内部回执与HANDOFF在releases/0.5.0-desktop-20261001-r1，无公开安装包；本轮计划收尾不等于Mac程序完成，见[本轮计划](../../exec-plans/completed/2026-10-01-macos-desktop-and-docker-retirement.md)、[Mac状态](../../deployment/macos-validation.zh-CN.md)。下方repair/Docker/VM记录为阶段历史，不构成继续这些路线的授权。

> **2026-10-01 0.5.0 Windows修复新候选已实际交付，独立VM尚未完成。** 新目录`releases/0.5.0-repair-20261001-r1`：Setup7355387e…ba01f9、EXE975006b0…83db1、固定SourceSHA5cc50fcd…6460a/972。有效可选AI计划关闭步骤不解析provider；新安装EXE全新无密钥SenseVoice中文Home正常success，中文编辑/无预选轨道Ctrl+K/undo/redo/多切/保存重开/实际GUI字幕四格式/12秒360帧含音频成片通过。原识别兔白→to白偏差保留；真实既有DeepSeek-v4-pro生产校对原创短句成功1/5次。精确旧4500ms工程captured/clip ID归属已修，原cue/词证据不变，另修legacy重复和多切舍入；新EXE同工程主体通过，纯色叠加无差异的审计限制保留，独立变化画面后续51项保存帧/范围导出/取消/队列通过。17,245安装载荷全SHA，A/展开B的949原文件/495模块零差异，B83定向回归通过，透明PNG/ProRes与旧r2像素/字节完全相同，原AAC链保持。C2,470文件单根47360542/treef757dcfa，增量纳入最新修复/部署，r2排除理由保持，不是B/旧历史授权。Docker Linux amd64 CPU实际下载/断网中文/批处理/Compose/缓存输出保留通过；Mac31文件平台/原生.app/手动CI准备完成，真实Mac全未执行。原VM23文件38,642,016,323bytes离线备份及收尾全SHA保持，缺启动密码；新可丢弃Win11实际安装后Tools/登录再冻结，一次有界恢复后停试，Guest Setup/Home未完成，未改宿主全局。原HEAD/index、旧包/用户数据保持；12:59:47UTC远端仍private/原refs、test.2草稿两附件及70Actions/0artifacts，v0.1.5完成项未重复。见[本轮计划](../../exec-plans/completed/2026-10-01-0.5.0-product-repair-and-platforms.md)、[验证](../../../releases/0.5.0-repair-20261001-r1/BUILD_VALIDATION.md)、[新HANDOFF](../../../tmp/repair-0.5.0-20261001/HANDOFF.md)。下方r2失败为封存历史，不代表新候选行为。

> **2026-10-01 最新完整源码已实际构建0.5.0，指定v0.1.5 Release已归档删除；公开仍未放行。** 最终`releases/0.5.0-20261001-r2`：Setup 1,004,833,644 bytes/SHA635c28e0…23b5c0a；产品0.5.0、channel internal-0.5.0-20261001-r2、SourceSHA3df5eef4…ce56dc/944输入，基础HEAD9e2e632a且dirty，构建后审阅提交ea300440保全最新采用输入。真实fresh PyInstaller/前端/Inno完成，实际安装17227文件全SHA一致；A与展开B分别对照931原文件/490编译模块零差异，B的8项定向测试通过。离线许可32、三语90+重启2、支持入口178+重启3、透明层/合成、准确test.2升级与14文件保留通过。安装EXE正常Home真实SenseVoice识别得到8 cue，中文Qt提交/保存重开及同工程12秒360帧带字幕视频实际完成；普通字幕四格式由安装载荷生产导出函数调用回读，非冻结GUI按钮验证。任务为degraded_success（本机不可用润色服务）；默认无AI密钥Home仍被校验阻止，剪切字幕保留断言新/准确test.2均失败，后续剪辑检查未执行；未宣称纯离线无密钥、物理IME/听感/中文质量或独立VM通过。VM冻结零重试。新B配对Source/部分材料与17归档准确索引已生成；C为2432文件最新有限源码范围/本地无父提交0bb38709、tree81b75c60，继承r2排除理由并增量纳入最新功能，不是Setup完整对应源码。六旧附件1080312904 bytes长期私有归档于C:/Users/12/2ByteASR-Private-Archives/v0.1.5-20261001，逐SHA复验后仅Release367206612删除成功/GET404；test.2草稿及两个附件、refs、70 Actions、0当前产物/private保持。v0.1.5 tag/76旧提交/4排除品牌blob/Actions入口仍待明确范围处理；旧r2单根覆盖方案已过时。原AAC媒体链/GPL历史/AppId/数据schema保持；Remotion/GSAP、原FDK组合、准确对应源码与品牌原件下游门仍开放。未推送、改写历史、删其他对象、转公开或发布0.5.0。见[完成计划](../../exec-plans/completed/2026-10-01-latest-0.5.0-build-and-v0.1.5-retirement.md)、[构建验证](../../../releases/0.5.0-20261001-r2/BUILD_VALIDATION.md)、[最新HANDOFF](../../../tmp/release-0.5.0-20261001/HANDOFF.md)。下方同日旧候选/首次公开记录保留为阶段历史，由本条更新当前状态。

> **2026-10-01 原私有仓库首次公开准备已完成，尚未转公开。** 正式入口继续使用NOTBAD314/2ByteASR；远端仍private/main cb44e9c，另有docs/release-0.2.6-test.2-zh、v0.1.5标签，76可获取提交。v0.1.5为非草稿6附件、test.2为草稿2附件；8附件与远端摘要一致的私有备份、70 Actions日志/71作业与Git镜像/bundle齐备，现存artifacts=0。旧历史含r2排除的3条品牌原件路径/4blob，因此不直接扩大r2许可结论；无确证凭据泄露。独立2431文件源码树仅9说明文档+1清单增量，GPL/第三方声明/功能源码和20演示资源保持；150入口相对链接/锚点及48图片链接通过，ZIP成员/本地Git blob全SHA回验，ZIP d8a79d5d…b5ccca。准备About/Topics、既有产品演示链接、社交预览与首次公开稿，未应用。旧Release撤草稿/删除、准确refs历史替换及Actions入口处置逐对象列备份影响，待用户决定；ref清理不等于服务器旧SHA清除，非敏感素材亦不保证获Support清理。无新远端仓库、推送、可见性变更、Release发布、旧包覆盖或新发行审计；原开发HEAD/index保持。见[完成计划](../../exec-plans/completed/2026-10-01-original-repository-public-preparation.md)与[本地交接](../../../tmp/original-public-20261001/HANDOFF.md)。

> **2026-10-01 已发送外部请求，原生AAC仅隔离比较完成，未采用。** Gmail向Remotion/Webflow两封精确请求均SENT，权利/材料待回复。断网固定输入实际Windows媒体构建移除FDK，其他能力清单保持，CLI透明/音画/CPU/NVENC及原组件+GSAP真实Remotion比较完成；透明新旧像素相同。AAC低码率客观差异保留，默认320k数据/旧42.875ms时序失败和新21.563ms通过分别记录；无听感或全矩阵宣称。完整Setup仍含原链且授权/对应源码门开放；独立源码r2不变。原四附件、GPL/README保持，无test.5/产品替换/例外/购买/发布/推送。独立Windows首页流程因既有VM冻结仍未执行，零重试。见[实际结果](../../legal/REVIEW.md)及当前计划。

> **2026-10-01 test.4定点纠正：mpv独立EXE事实已关闭；自有接口与有GPL依据的splitter材料可独立提供。** 封存PYZ/配对源及既有实际进程回执一致：mpv.exe＋HWND/JSON IPC，前轮libmpv动态绑定说法撤回，§7/顾问问题已纠正；进程边界的法律判断不自动放行。39ddfbb无整体授权，20件相同字节从明确GPL固定50b6a0c0配套提供，9件不同旧文件及4件非必要Remotion副本暂不在独立源码范围。新纯源码r2逐成员SHA通过，原r1/四配对附件保持；该范围可独立提供，不冒充Setup完整对应源码或可直接全功能构建。作者优先保留Remotion；朋友绘制图标商用事实替代购买说法，正式图标不动。许可/源码、产品验证、未批准操作三个状态分列：[REVIEW](../../legal/REVIEW.md)。4身份/8查看器、Rust/Cargo、图像/12秒导出/数据保留结果继承；VM冻结为环境阻塞，首页串联未执行，本轮停止重试。AAC/例外/外部联系未实施；GPL及README不改，无test.5、推送/发布/可见性变更。

> **2026-10-01 test.4接续：许可审计遗漏和纯源码范围已定点处理，VM首页串联仍未执行。** 独立清单预期替代写死test.3，4项身份测试通过；未改封存EXE，直接执行其冻结共享许可查看器补8项文档/离线检查。新增准确Rust/Cargo源码增补和纯源码范围ZIP，排除预编译/品牌原件/原任务夹具、两JSON副本脱敏，补3个C#构建源，逐成员SHA已验。作者确认无外包/已知复制、购买品牌仅确认商用；完整Setup原件再分发权仍缺。A/B及原生AAC具体方案和构建者请求已写入[REVIEW](../../legal/REVIEW.md)，未采用例外或实施媒体替换。用户重启登录后VM Tools持续RPC超时且来宾桌面卡住，模型步骤未执行；已关闭素材/12秒导出/PyAV版本/升级卸载结果保留。原test.4四附件SHA、GPL和主README不变，没有test.5、推送或发布；源码范围与完整Setup分别仍有明确剩余门，见[计划](../../exec-plans/active/2026-09-30-test3-public-gates.md)。

> **2026-10-01 test.3 首次公开剩余项已定向处理并生成独立test.4，仍未放行。** 两组无授权游戏图像已换为原创SVG/atlas及PSD/XCF背景，保留模板图层/编辑能力并实际入包。新Setup/配对源码在releases/gpl3-20261001-r3，Setup SHA f7ae11dd…ccbf；新展开源树真实构建948输入/489编译模块零差异，VM安装17199文件全匹配。原test.3和test.4的12秒严格导出通过，4秒断言根因为53ms集中交付与80ms刷新合并，失败保留、后续检查已独立执行。无开发工具独立Windows完成SenseVoice冷准备/真实自检识别、微软拼音、保存重开及字幕/视频导出；识别结果随后导入为编辑夹具，首页识别串联尚未验。升级34项/卸载37项隔离用户文件SHA不变。新包模型GUI重试因按钮不可命中未执行，桌面恢复待续；源码入口审计两项写死旧版本失败保留。补17个准确上游源码归档，关闭PyAV两项错误版本疑点；Remotion/GSAP组合权利、FDK混合构建、具体源码/贡献及公开范围仍阻断。旧包/GPL/主README未改，未推送/发布/改可见性。见[当前计划](../../exec-plans/active/2026-09-30-test3-public-gates.md)、[结果与关闭条件](../../legal/REVIEW.md)、[脱敏证据](../../legal/test3-public-gates-evidence.json)。

> **2026-09-30 自有代码正式采用GPL-3.0-only，独立内部候选已实际构建/安装；公开发行仍阻断。** 作者已接受商用和收费分发，旧自定义禁售/收费边界方案归档。根GPL原文、三语README许可段、贡献/npm元数据、安装器与共享离线入口一致；原介绍/截图/演示保留。最终附件在releases/gpl3-20260930-r2：Setup test.3/channel gpl3-internal-20260930-r2，SHA `0c00cd7d…85c3a0e`；主源包 `a1b8af33…9622c3`、第三方部分材料包 `0a5fa1fd…49e923e`，完整哈希见目录SHA256SUMS。源包全新展开后真实构建，复用现有构建环境；SourceSHA `e2de2a8d…6be929b`、基础HEAD9e2e632a且dirty，BuildTruth940输入/927原文件/489模块零差异。实际安装17194文件逐SHA一致，安装器嵌入许可与GNU原文同SHA，四项Qt排除/FireRed标识/第三方材料实际入包。离线入口、工坊、真实导入保存重启、字幕4格式通过；4秒100帧成片完整解码及字幕帧通过，另验CPU HEVC；**旧i18n同输入和新包均失败于processed_preview_changed，不报整套导出通过**。原三Setup、日常入口与用户数据未改；另一任务support-daily的test.3为不同身份。Remotion/GSAP与GPL组合权利、第三方完整对应源码、商业素材/贡献权属及公开范围仍开放，真实系统IME/全模型/长时与第三方重编译未验。未推送、发布或改可见性。见[当前审阅](../../legal/REVIEW.md)、[证据](../../legal/gpl3-migration-evidence.json)、[完成计划](../../exec-plans/active/2026-09-30-gpl3-migration.md)。

> **2026-09-30 支持弹窗已按反馈居中美化并接入日常入口。** 标题/正文/底部操作居中，局部主题渐变、柔和强调底色和同色系渠道按钮，五主题热切换；支持与永久关闭语义不变。16项行为测试通过；源码175%/250%、候选EXE175%、原根启动器→实际日常EXE250%均各178项GUI+重启3项通过（同一场景重复，不相加）。新日常 `dist/2ByteASR/2ByteASR.exe` 为 `0.2.6-test.3` / `support-daily-20260930`，SourceSHA `5dff7ddd…f46ae5`，EXE SHA `4bceca36…75f87b8`；936输入、924随包原文件、488编译模块Build Truth零差异。旧日常完整保留 `dist/previous-support-20260930/2ByteASR`，根启动器和快捷方式未改，无强停或用户配置修改。构建锁定当时完整源码快照，后续并行GPL专用审计增量未混入，不继承或宣称GPL公开发行验收。未重建Setup、未发布/推送。见[本轮完成计划](../../exec-plans/completed/2026-09-30-support-polish-daily.md)。

> **2026-09-30 自愿开发者支持入口已在当前项目源码实现并完成真实入口验收。** 检查更新左侧新增小型主题按钮，三段短文、PayPal/爱发电固定外链、正常关闭与一次确认永久隐藏；三语齐全，无自动网站请求/支付状态/恢复或再次提醒。沿用主题同一用户级 QSettings 的 `ui/support_entry_hidden`，sync/status 成功后才隐藏，写入失败保留入口。37 项定向/既有回归通过；quick_start 正常入口私有桌面实际 DPR1.75（172项+重启3项）与DPR2.5（178项+重启3项）通过，包含三语×五主题、900/1100/1440窄窗、热切换、两个错误弹窗、两个工程切换及Studio返回。数字为重叠覆盖，不相加为独立用例。外链拦截核对精确 URL，未真实访问支付站或付款；无正在推理/播放中的长任务并发实测。agy未登录，回退直接检查原生截图。源码本地审核分支 `codex/support-entry`，原分支/index/既有改动保留；未重建EXE/Setup、未发布或推送。见[完成计划与证据](../../exec-plans/completed/2026-09-30-voluntary-support-entry.md)。

> **2026-09-30 首次公开许可阻断项已推进，尚未放行。** 修正拟议许可对应源码笔误/逐许可方恢复机制，修正组件权利人误归因；FireRed五文件补修改声明且AST不变。查明QtDataVisualization可选qtpy导入、VirtualKeyboard插件收集来源，spec仅排除四文件；独立副本启动/Studio/工坊/字幕回读及短视频生成已验证，原包与副本均有同一两秒预览数量断言失败，未报整套全绿。PyAV重封装仍存在编码器查找依赖，提出LGPL构建与opaque调用方案，未替换依赖；Remotion16媒体文件的固定来源链闭合并补源码，compositor x264/x265基础revision已从实际DLL定位并补源码，预编译构建参数/补丁及fdk-aac-free原文仍缺。GSAP按垂直字幕工具实际用途待判，不以AI生成判禁止。公开快照只读准入边界已落地，旧历史/附件未批准；根LICENSE/README与两份旧Setup保持。另一个任务生成的i18n Setup单列，未纳入本轮审计。未推送、未发布、未生成许可新候选。见[逐项处理与缺口](../../legal/REVIEW.md)、[证据](../../legal/blocker-evidence.json)、[完成计划](../../exec-plans/active/2026-09-30-release-license-blockers.md)。

> **2026-09-30 中文、English、日本語界面本地化已更新日常 EXE 与新 Setup，并完成实际入口验证。** 沿用同一词表，英日各3816项；覆盖首页、工程库、Studio、设置/工坊详情/术语/AI面板/导出及动态状态，修正热切换缓存与长文案布局。默认名按来源和编号显示，旧名保守兼容、用户自定义内容不改；无批量磁盘改名。108项定向回归通过；最终候选EXE、根启动器→日常EXE、真实Setup安装后的EXE各90项GUI＋2项重启通过（同一覆盖，不相加为独立用例），各有真实4秒导出。识别运行/完成/失败和外部AI分支未新推理，以受控回调/测试覆盖，不宣称实跑。Build Truth924输入/913原文件/484模块零差异，安装载荷16950文件逐SHA一致。日常 `dist/2ByteASR/2ByteASR.exe`、新包 `releases/i18n-20260930/2ByteASR-Setup-0.2.6-test.2.exe`；channel `i18n-20260930`，SourceSHA `29936054…f54a799`，EXE `f4247c68…88ba7bc`，Setup `aeba2f72…508a4cf`。旧日常目录完整保留 `dist/previous-i18n-20260930/2ByteASR`。真实六图和身份清单在该release目录；仅本地交付，未上传。工作区原有改动保留，构建明确dirty；详见[完成计划](../../exec-plans/completed/2026-09-30-complete-ui-localization.md)、[架构决策](../../adr/0079-language-neutral-ui-presentation.md)。 构建完成后另一项并行工作修改了 Qt 裁剪 spec；最终复核的应用原文件与484编译模块仍零差异，仅当前构建清单不同。本包构建时 spec 原件及 SHA 已留存于 releases/i18n-20260930/2byteasr_main.build.spec 与 build-input-snapshot.json，使用该快照重算源码指纹仍为29936054…f54a799；未改动或回滚并行修改。

> **2026-09-30 拟公开版本许可草案与第三方材料已整理，尚未采用新许可或放行发行。** 中文草案及普通用户说明在docs/legal，根Apache LICENSE和三语README保持。作者确认未向第三方交付带Apache/MIT版本，外部贡献/合作素材权利未核实；服务、托管、捐赠广告/捆绑备选未替作者决定。604条分层目录、553份原文/源码/构建材料（19.81MB）已整理；448条关联具体材料，156条仍无独立原文，不自动放行。Qt/图标字体/模型sidecar及PyAV等部分源码已补，x264 README与构建脚本revision矛盾新增记录；组合GPL、定制许可、完整对应源码和素材权利仍开放。原文SHA/1640本地链接及静态打包收集/草案排除检查通过；两份旧Setup哈希不变，未重打包或验证新包。见[审核入口](../../legal/README.md)、[未决事项](../../legal/REVIEW.md)、[第三方声明](../../../THIRD_PARTY_NOTICES.md)、[完成计划](../../exec-plans/completed/2026-09-30-license-materials.md)。

> **2026-09-30 首次公开发行实际内容审计已交付，公开发布门仍未关闭。** 锁定品牌Setup `0d2796a1…c88878c`（993146272 bytes）；直接解包、交付树及既有安装树16578项逐SHA相同。源码快照可对应，基础HEAD为3623f6f且dirty，不能声称干净commit或可复现构建。604条A/B/C/D/E清单、脱敏扫描、上游原文和许可交接已归档。PyAV编码库、Qt GPL模块、Remotion/GSAP边界、对应源码及游戏素材原件授权仍开放；源码历史媒体和远端旧Release附件未获整体放行。没有确认有效作者秘密，亦未验证凭据有效性。根LICENSE、README、运行逻辑、旧包、用户数据与远端状态未改；未重打包。见[审计报告](2026-09-30-public-distribution-audit/REPORT.md)、[许可交接](2026-09-30-public-distribution-audit/LICENSE_HANDOFF.md)、[完成计划](../../exec-plans/completed/2026-09-30-public-distribution-audit.md)。

> **2026-09-30 英文和日文产品介绍已同步 GitHub main。** `cb44e9c15c61b76b177ba314ae5f08c6d3cc4dc7` 仅更新两份README并新增各自演示/指南，共6份文档；品牌、功能、安装条件与中文一致，共用主页PNG和5张GIF。两语言浅深1200/390预览通过，108个三语相对链接与9个锚点在发布树通过；远端6文件字节、GitHub渲染HTML和6个本地化锚点回验通过。英日浅深本地预览及源码ZIP已同步，原开发分支/index保留。见[完成计划](../../exec-plans/completed/2026-09-30-readme-en-ja.md)。

> **2026-09-30 中文产品首页已更新到 GitHub main。** 用户授权后精简 README、演示和使用指南，删去重复静态替代入口、证据免责与内部待审文案；主页 PNG 与五张固定镜头 GIF 保留，演示只保留简短标识。提交 `d5db5a42592ea827bb327dc355dfb69778d75386` 基于远端 main 单独快进，19 文件（3 文档、16 图像）。本地浅深1200/390预览、1045帧/40ms检查、36相对链接通过；认证API核对19文件Git对象，下载回验3文档和5GIF字节，并核对GitHub实际渲染HTML。五GIF合计3.61MiB。浏览器未登录私有仓库，未声称完成登录态页面像素验收。仓库仍私有；本轮只更新产品介绍，Release附件与桌面程序沿用前轮。原工作分支/index和其他开发内容保留。见[完成计划](../../exec-plans/completed/2026-09-30-readme-publish.md)。

> **2026-09-30 README 动图反馈已修订，新版已提升日常入口。** 首图改主页PNG，撤下重复17秒总览；主力转写/字词切分/候选采用/直播切片/原字幕作品改为五张固定画幅GIF（25fps，合计3.35MiB），共用原交互组件，四功能镜头无滚动且顶栏逐帧固定。真实点击状态、1045帧全解码、浅深1200/390预览、网站10项检查通过。透明工作台卡片保留，跟随最近打开的有效工程封面，覆盖相对路径、canonical缩略图异步生成、同路径替换及返回首页；2项测试与正常源码/候选EXE/日常启动器子进程各144项通过（非独立覆盖总数）。日常链路为原根启动器/开始菜单→`dist/2ByteASR/2ByteASR.exe`，版本test.2/channel `daily-20260930`，SourceSHA `db7b1043…c6fae04`，EXE `c09bd8c1…c962183`；Build Truth零差异。旧包完整保留 `dist/previous-daily-20260930/2ByteASR`，无强停或配置清空。**本次更新EXE，未重建Setup；本地审核提交，未推送/发布/部署。** 见[本轮计划](../../exec-plans/completed/2026-09-30-readme-motion-daily.md)。

> **2026-09-30 桌面品牌已进入独立新 EXE 与实际安装产物，根中文 README 已完成动态本地审核稿。** 实测旧日常进程仍来自 `dist/2ByteASR`（test.1 / SourceSHA 4410a390…7629de），开始菜单经根启动器指向该旧包；未关闭或覆盖。新程序 `dist/brand-review-20260930/2ByteASR/2ByteASR.exe` 使用原角色＋2ByteASR＋兔白字幕，清除用户可见优兔泊、无竖线、中文27px/800，窄窗保留品牌并收起导航文字；空配置grape、原warm保留、主题/语言/Studio切换已验。独立EXE与Setup均已构建，Setup实际安装exit0，安装后EXE与最终交付路径均运行通过；16578载荷文件双目录逐SHA一致，917输入/906原文件/479编译模块Build Truth零差异。版本test.2，channel `brand-review-20260930`，SourceSHA `6a450955…3dce4b1`，EXE `d9533a8c…57eec7d1`，Setup `0d2796a1…4c88878c`；不等于远端旧test.2草稿附件。网站仅首屏左列布局右44/上28px（1440×900），保留原动画；10项状态与25项浏览器检查、多视口/手机/低动态/file通过。根README新增17.1s总览/7.45s切分撤销/7s候选采用/4.54s原作品GIF，合计7.41MiB、静态关键帧、来源/复现脚本与本地65.84s完整视频；本地浅深390/1200预览及49链接通过。**本地审核提交，未推送、未更新main、未替换远端附件或公开部署；GitHub新README线上渲染、干净VM/签名/公开分发门及人工审美未验。** agy未登录，回退本地读图；空工程库返回时出现None项目的媒体回调异常，记录待查、不扩张本轮功能。详见[本轮计划](../../exec-plans/completed/2026-09-30-brand-build-dynamic-readme.md)、[演示](../../product-demo.zh-CN.md)。

> **2026-09-30 产品页滚动/时序精修与桌面品牌源码已完成本地验收。** 保留同一紫色软件舞台，取消标题节点反复下沉回升与三角色回总览；角色直接接主力，结构先就位再填字幕，切分/候选采用随滚动推进，滚轮立即撤下旧自动预览。三角色莓红/蓝紫/梅紫，居中标题先行，完整 Studio 尺寸连续、旧说话人层不再重叠。网站10项检查、Chromium25项+最终过渡5采样、7档视口/低动态/HTTP/file通过；65.64秒真实wheel连续录像全解码，滚动rAF p95 16.8ms/max33.4ms（诊断，非显示fps）。源码ZIP重建三产物SHA一致，190本地链接与6件原美术SHA通过。真实桌面默认grape、中文27px/800、10px并列间距、无竖线，正常源码入口全新隔离配置11项GUI与4项主题测试通过，已有选择保留。**桌面EXE/Setup未重建；真实后台标签、物理触屏、Safari/Firefox、实际缩放和系统双击未验。** 网站源码包附桌面真实受影响文件/补丁；仅本地审核，无公开部署。见[本轮计划](../../exec-plans/completed/2026-09-30-product-motion-brand-polish.md)、[A–G验收](../../../website/product-review/VALIDATION.md)、[审核页与录屏](../../../website/product-review/index.html)。

> **2026-09-30 连续软件舞台重构已在原仓库完成并重建为本地审核稿。** 本条覆盖前轮独立章节的呈现：同一主页外框由右至中，原角色卡局部放大、收拢为来源栏；A/B 文字落入同一轨道，字词时间→真实切分→三候选采用→同一列表/预览/审核/多轨展开完整 Studio。保留手动编辑与固定搜索、专业术语库、直播无详情弹窗及原木刻/CRT。10 项单元检查、纯滚动/手动/快进回退、4 档桌面与390手机/低动态、HTTP和file独立HTML通过；65.96秒未剪辑纯wheel录屏、源码ZIP重建三产物SHA一致、ZIP CRC/91链接/原6件美术文件SHA一致。真实后台标签暂停、物理触屏、Safari/Firefox、实际浏览器缩放及系统双击动作未验；用户审美尚待观看。只交网站源码与本地成品，不改桌面配置/工程、不调用付费服务、不发布。见[本轮计划](../../exec-plans/completed/2026-09-30-product-continuity.md)、[架构](../../architecture/web-demo.md)、[审核页](../../../website/product-review/index.html)。

> **2026-09-30 产品页滚动叙事已在原仓库源码实现并重建，形成本地审核稿。** 同一主页持续驻留，依次聚焦模型分工、预置识别、说话人双轨；继续滚动完成字词定位、1→2→4→7段实际切分、Studio式三候选比较/采用，再接续同一编辑结果到Studio、术语、直播、AI作品及底部目录/下载。首页5.5秒循环，快速悬停/退场/相邻切换，固定搜索保留；剃刀wheel/静止鼠标不接管，真实输入后持续保留，显式恢复。直播三场景左选右联动，删除详情弹窗。9项测试、7档视口（含短屏/390/3840）、低动态/手机手动、HTTP及file独立HTML操作、源码ZIP独立重建同SHA、ZIP CRC与审核链接通过；52.40秒连续可见浏览器录像全程只有wheel。木刻/CRT原6文件SHA一致。不调用付费服务、不动桌面配置或工程、不发布；物理触屏、真实浏览器缩放、系统双击手势和用户审美仍未验。见[本轮计划](../../exec-plans/completed/2026-09-30-product-scroll-narrative.md)、[架构](../../architecture/web-demo.md)、[审核入口](../../../website/product-review/index.html)。

> **2026-09-30 产品页第二轮精修已形成本地审核稿，尚未公开发布。** 本条覆盖上一轮居中首屏：左侧品牌/标题、右侧原主页，加入兔白字幕，标题疏朗，删除四步流程。主页空闲轮换模型/术语/Studio焦点，桌面滚动驻留；同一局部窗口65+90ms展开、相邻立即换、85ms离开收回。剃刀逐步6切点→7段，只滚动结果列表；手动、输入焦点优先，12秒空闲恢复追加而不重置。直播候选换为残血反杀与翻车后嘴硬，采用联动选区。6档视口、8项检查、普通/内嵌布局正文一致、源码ZIP独立重建同SHA通过；约52秒实际采样录像、截图、中文README和双ZIP已更新。file双击、实际缩放、物理触屏及用户审美仍未验。仅本地审核提交，原开发分支/index和桌面/用户数据保留，不推送、不部署、不发布。见[计划与验收](../../exec-plans/completed/2026-09-30-product-page-round-two.md)、[网页架构](../../architecture/web-demo.md)、[审核入口](../../../website/product-review/index.html)。


> **2026-09-29 产品页精修已形成新的本地审核稿，尚未公开发布。** 首屏居中两行标题与同一真实主页，阅读顺序为识别→字级编辑→独立术语库→切片/特效→模型→下载。新增非均匀词边界剃刀（多切/合并/撤销/重置/局部键盘）、图五术语库筛选/确认/应用计数、源码结构的切片候选及选区；共用悬停/固定窗口，木刻/CRT等高且手机完整等比显示。1440/短高/2560/3840/1024/390浏览器、8项检查、普通/单文件一致性、源码ZIP独立重建同SHA通过；35秒采样录像、截图、README与双ZIP已更新。file双击、实际缩放、物理触屏与用户审美未验，切片独立截图缺失已披露。仅本地codex/product-story-review提交，原开发分支/index、桌面和用户数据保持；不推送、不部署、不发布。见[本轮计划](../../exec-plans/completed/2026-09-29-product-page-refinement.md)、[网页架构](../../architecture/web-demo.md)、[审核入口](../../../website/product-review/index.html)。


> **2026-09-29 网站方向已纠正为纵向产品介绍，局部原主页可交互，中文本地待审。** 本条覆盖下方完整网页工作台方向。默认入口为 `website/product/` 的单页长页，顶部章节锚点、忠实原主页与23项统一模型目录；模型选择更新组件、断句开关与短回放、字词拆分对比、CRT/木刻成果回放可操作。自动浮层仅在原主页内，手动暂停且不覆写选择；手机与减少动态效果关闭自动。无点击完整阅读、390–3840 CSS宽度、模型详情/选用/键盘及4项控制/打包检查通过；真实首屏/章节画面、25秒录像、浅深README预览、内嵌HTML与源码/成品ZIP已整理。file双击路径及真实缩放受工具限制未验，agy未登录，用户审美未确认，计划保持active。只改网站/中文文档与展示素材；`codex/product-story-review`仅本地提交，当前开发分支/index及桌面、用户数据、安装包不变，不推送、不部署、不发布。见[计划与开放项](../../exec-plans/active/2026-09-29-product-story-page.md)、[网页架构](../../architecture/web-demo.md)和[审核入口](../../../website/product-review/index.html)。


> **2026-09-29 可交互网页重做已形成独立本地审核稿，仍有开放验收项。** `website/` 使用真实组件和统一会话状态，23项公共模型目录/22可选项/10在线项；选模型→可取消示例任务→工程→Studio编辑→当前字幕输出，以及工坊配置、术语、两种既有设计、XML片段序列均可操作。10项状态测试、五档视口与窄窗/手机实际浏览器操作通过，已整理截图、33秒采样录像、静态预览包及重写后的中文README本地浅/深色渲染。任务和AI候选是预计算回放；字词使用非均匀测试fixture，真人语音素材缺失；原生下载落盘回读及浏览器缩放未验，审美等待用户审核。旧静态页仅保留历史，本轮审核入口改为独立前端。`codex/interactive-web-review` 仅本地提交；不推送、不公开、不替换安装包，不改业务、用户数据、许可证及英日文。见[完成计划](../../exec-plans/active/2026-09-29-interactive-web-demo.md)与[网页架构](../../architecture/web-demo.md)。

> **2026-09-29 附件基线中文产品页已交付审核。** 私有审核分支200807d：README改为直接定位、8项功能、四层流程、模型/格式/安装条件；HTML沿用用户附件的中性深色与轻分隔，原样使用两张真实WebP，提供完整目录与内嵌单文件。旧slogan、六卡片与编号按钮衍生图已退出正文，原图保留。桌面1440×1080、390×844、键盘大图交互及GitHub真实渲染通过；file协议双击未作自动化实测。未修改业务、用户数据、安装附件、发布状态、许可及仓库可见性，Release仍Draft+Pre-release。此前数据入口和发布门仍开放，本条替代上一条展示方向；中文等待确认。见[本轮计划](../../exec-plans/completed/2026-09-29-astra-showcase-rewrite.md)。

> **2026-09-29 中文展示图示化审核稿已交付。** 私有审核分支更新至a146fd2：README以流程图、6个短卡片、识别/Studio两主图呈现，产品主体文字约减少57%；新增静态紫黑HTML介绍页与四张用户截图导视，日志路径已遮盖。HTML宽/窄屏、图片查看交互、GitHub实际渲染及390px纵向流程已检查；file协议自动打开受工具限制，未宣称实测。Release仍Draft/Pre-release，原两附件身份与摘要不变；仅新增图文入口。未改应用功能或日常入口。中文语气、标注密度和术语库/动效补图待用户审核；此前恢复/发布门仍开放。见[本轮交付计划](../../exec-plans/completed/2026-09-29-visual-product-overview.md)。

> **2026-09-29 数据根与中文展示纠偏，尚待日常入口验收及新配图。** 9项模型权重文件/锁定SHA有效，原82份工程文件可解析且前后SHA一致；42份源媒体路径失效、1份空路径未恢复，不宣称全部视频可用。已备份配置/索引/工程，修复统一用户根、完整模型候选优先、损坏索引显错与QA隔离标记；47项定向测试及真实49字幕视频工程副本保存重开通过。独立r3 EXE Build Truth通过，正式根只读检查一致，但用户按Esc停止电脑操作后未切换日常入口，最终冻结GUI和重启仍待验。源码仅本地提交a531644。中文审核分支698b8b4已重写README/Release并移除旧演示图；Draft仍私有且附件不变，GitHub HTML已验、浏览器像素待验；新素材及新包版本待用户确认。详见[当前计划](../../exec-plans/active/2026-09-29-data-roots-and-showcase-correction.md)。

> **2026-09-29 GitHub中文展示已交付私有审核草稿。** 审核分支`docs/release-0.2.6-test.2-zh`从远端main独立生成，仅9个文档/图片文件，最新dcd2ea1；四张图来自同SHA安装候选真实界面，人工示例不冒充识别评测。Draft 398843974保持draft/prerelease，已上传原Setup与SHA256SUMS，下载回验993126546 bytes及SHA `9c64952b…43c857b6`一致。仓库仍私有，标签仍只有v0.1.5，本地开发历史未推送。真实GitHub深色/390px窄屏及附件通过；浅色切换未生效，未验，计划保持active。未公开、未发Discord、未改About、未翻译；日常包不变。前条候选冻结记录中“未上传/无远程下载地址”已由本条私有草稿状态更新，公开发布门槛仍保留。见[中文展示计划](../../exec-plans/active/2026-09-29-github-showcase-zh.md)。

> **2026-09-29 当前满意版本已冻结为独立0.2.6-test.2安装候选，未公开发布。** 日常根入口及dist、正式配置的7项保护哈希不变；原1730文件快照无缺失。只修3个实证安装阻断：启动日志可写位置、uv约束路径空格、SentencePiece中文路径。最终r5完整14826输入清单SHA `68cd3926…e3aab8`，EXE `79aa3ae3…3f10d13`；r5b Setup `9c64952b…43c857b6`，993126546 bytes，交付在`releases/0.2.6-test.2/`。实际Setup安装到仓库外中文空格路径，16573载荷逐SHA一致；110定向自动测试、GUI55/10/37/29/20检查通过，2秒60帧字幕成片完整解码，旧test.1升级/卸载及6类合成数据保留通过。SenseVoice CPU全空准备87.125秒、重开复用5秒及短语音识别通过；MOSS CUDA全空准备823.562秒，两名真人20.78秒A-B-A-B身份保持，实际GUI保存18字幕/2轨/2份分轨SRT。旧MOSS综合脚本在识别11项通过后仍有旧E断言失败，另有既有源码卫生2项，不称全仓库全绿。**用户确认本包干净VM未验；正常快捷方式/首次向导、只读安装树完整模型准备未验，未签名，GPL/Qt对应源码材料及Remotion再分发范围、公开渠道仍未关闭。** 历史SourceSHA漏SenseVoice worker，以完整manifest及worker独立SHA补足；其余11模型未全链路实测。计划保持active，未替換日常包、未上传、无远程下载地址。见[本轮计划](../../exec-plans/active/2026-09-29-windows-release-preparation.md)与[发布验收报告](../../../releases/0.2.6-test.2/构建与验收报告.md)。

> **2026-09-29 E播放头接续、前后缀历史下拉、检查整页删除已更新日常EXE。** 明确撤销旧E手选永久优先：当前字幕/空白前方最近cue随播放和seek解析，主动Esc/空白取消抑制同目标反选，下一目标或E恢复；手选供Q/W等操作，编辑会话固定原cue_id，跨B/分页/过滤仍提交A。前后缀分别保存精确当前值与20条MRU，空值有效，旧NOTBAD迁移，字幕/视频同名规则及说话人消歧保持。移除检查页、专属扫描与安全修复回调，保留列表复核/完整性/锁/撤销/发布保护，无隐式批量修复。209项去重定向自动用例通过（另有4项布局/真实同步验证）；6项旧失败在入口包复现并记KNOWN_ISSUES。源码55+重启10、候选55、根日常55+重启10及交叉37/28/29/20全部通过；5份2秒60帧MP4/15份字幕独立解码回读，MP3目标PID16420的1x/2x回采有效。实际根子进程为dist/2ByteASR/2ByteASR.exe，SourceSHA `4410a390…7629de`、EXE `0dc701ba…34e54f0`，910输入/899原文件/476编译模块Build Truth零差异。旧包完整保留，Setup未重建；本轮无新模型推理/云调用或人工听感认证。251个入口旧修改全部保留，20注册表偏好/3配置文件前后相同。见[逐条验收与限制](../../exec-plans/completed/2026-09-29-cue-target-affix-checks.md)、[ADR0078](../../adr/0078-playhead-edit-target-and-export-affix-history.md)。

> **2026-09-28 MOSS单轨退化、字幕Q/W/E与关闭跟随分页已修复并更新日常EXE。** 同一最终分析PCM上的最小MOSS与真实EXE原始输出完全相同：13段S01=5/S02=8；旧工程低频策略首次合为单轨，现明确MOSS保留两身份，最终21字幕7/14，界面/导出2轨，ID与S00/S01展示名分离。明确single保持关闭。Q/W按明确字幕目标调整单条边界，视频自动高亮不劫持多轨波纹；E以选中cue_id优先并冻结编辑目标；follow关闭仅越界左对齐，尾部空白不改工程时长。179项定向自动测试、源码/候选GUI各51项、日常根入口62项、最终EXE多素材37/按住拖动28/配置MP3首次29及重启20项通过；1x/2x自然跨三页、编辑保焦点和目标音频PID回采均有证据。实际根启动器子进程为dist/2ByteASR/2ByteASR.exe，SourceSHA `07007594…894619f`、EXE SHA `332ec033…6d173589`，906输入/895原文件/473编译模块Build Truth零差异；旧包完整保留，Setup未更新。既有两项发布卫生问题仍红；无人工身份真值，不认领真人分离准确率。入口251个旧修改已备份且无文件丢失，正式数据/设置/模型和系统设备未改。见[四项根因、关键函数、全部验收与限制](../../exec-plans/completed/2026-09-28-moss-cue-edit-paging.md)、[ADR0077](../../adr/0077-explicit-cue-targets-and-speaker-identities.md)。

> **2026-09-28 通用片段/按住波形/稳定说话人名已更新日常EXE，Nemotron真人质量未通过。** 复用clip资产映射与原子事务，统一视频/关联音频拖动暂态、速度源区间、碰撞锁/取消/边缘滚动；修复深源102秒被15秒工程尾截断、解除关联后重复补链与音频rate/gain持久化。显示名按稳定身份持久化，旧S00与NEMO_00不合并，未知为待确认。232项定向自动测试通过；源码GUI28/37/29项，最终日常EXE按住事件28、编辑播放37、配置命名29及重启20、真实双FLV短范围4项通过；MP3目标EXE进程1x/2x回采有效声音。实际根2ByteASR.exe启动dist/2ByteASR/2ByteASR.exe，SourceSHA `10160b2d…0a218edb`、EXE SHA `a50ed96c…49c1027`，903输入/892原文件/472编译模块Build Truth零差异；旧包保留，Setup未更新。同一真实48秒PCM上官方流式与集成差约1.19e-7，官方离线19/19冻结字幕归属一致；Nemotron相对MOSS有4.48秒未匹配活动，**无人工身份真值，不能判谁正确或宣布质量修好**，计划保留active。入口251个未提交文件已归档保护，正式设置/模型/工程未改。详见[四项根因、函数、逐项证据与限制](../../exec-plans/active/2026-09-28-universal-tracks-speaker-quality.md)、[ADR0076](../../adr/0076-clip-preview-and-speaker-presentation.md)。

> **2026-09-28 配置、MP3与字幕保真已更新日常EXE。** 修复旧方案回写和角色路由覆盖、旧配置默认值迁移、V1纯音频选片及transport时钟代次、紧密断界与数字/重复保真。208项定向自动测试通过；源码与最终日常EXE均完成24项配置/播放、两次重启各15项、时间轴37项、真实Nemotron开关任务46项。两次必要短API请求均命中deepseek-v4-pro，最终HTTP200且返回model一致。最终EXE目标PID回采1x/2x等均有有效输出；源码Python会话被系统静音，未改系统状态，不称源码可闻/人工听感通过。四份SRT81条保存导出无改写，72源段本地回放数字事件守恒；原声20重复位置未人工定位。日常根2ByteASR.exe实际启动dist/2ByteASR/2ByteASR.exe，SourceSHA 19816ec7…0d4120f、EXE SHA 2ea747fa…1f85b715，900输入/889原文件/471编译模块/7主题资源Build Truth零差异，旧包完整保留；Setup未重建。正式配置和工程未改写。见[完成计划与全部证据](../../exec-plans/completed/2026-09-28-config-audio-subtitle-fidelity.md)及[ADR0075](../../adr/0075-task-role-snapshots-and-numeric-events.md)。

> **2026-09-28 Studio多素材、锁定轨与智能口播独立候选已交付。** V2锁定覆盖空白删除与属性编辑；Ctrl+K/Q/W按播放头查询全部未锁视频轨，统一工程区间剪切；V2↔V1移动保留片段/真实音频身份和已知字幕实例。源/工程坐标、深源定位、缓冲播放请求及全工程终点已修复。本地FireRedVAD分析当前剪辑混音，最新447.204s工程38候选/实际缩短42.510s；同源900s真实素材82候选/155.400s。213项定向回归、源码101项完整流程及最终62项检测补验、最终EXE99项通过；独立成片12项与真实V2剪口6项通过。冻结前包已完整播放447.204s，最终包464个共同模块仅口播进度处理变化，播放/编辑代码一致。Windows进度文件读锁有界重试已复验。Build Truth896输入/885原文件/468编译模块零差异；SourceSHA `c932f017…4dd4e9d3`、EXE `670a1c05…549f2b1c`，Git174d244/dirty。候选`dist/candidate-studio-multisource-20260928/2ByteASR/2ByteASR.exe`，旧版与原工程保留。额外宽测3项未通过/超时及混合音轨无法保证主播身份、人工听感未验均列明，不宣称全仓库全绿。见[验收与边界](../../exec-plans/completed/2026-09-28-studio-multisource-speech-editing.md)。

> **2026-09-28 Studio时间轴独立修复候选已验证，未替换日常入口：** V1/V2共用移动/两端裁边/剃刀事务，Q/W按目标片段局部闭合，有限空白点击Delete，8逻辑像素整数ms吸附；AV/字幕锁原子拒绝、原cue保护、Undo/Redo、I/O和保存恢复同步。234项定向回归通过；源码GUI73门+真实V2保存重开补验71门；最终候选GUI74门、额外DPR2.1875的71门、独立媒体18门通过。完整保留source30–50分钟→timeline0–20分钟并生产导出1200秒，2400帧全绿/逐秒700Hz及单A1设备前PCM吻合；真实FLV两秒成片与已保存重开的源映射匹配。候选`dist/candidate-timeline-edit-20260928/2ByteASR/2ByteASR.exe`，Git379dccf/dirty，SourceSHA `1182a69b…c2b53fa`、EXE SHA `997a8d62…ad8e451`，893输入/882原文件/466编译模块Build Truth零差异。日常根入口及EXE哈希未变；V2逐字幕clip绑定当前schema无字段，不冒称实现；扬声器听感/完整4K长片性能未验，既有发布卫生2失败保留。见[完整验收、根因和边界](../../exec-plans/completed/2026-09-28-studio-timeline-editing.md)。

> **2026-09-28 按用户要求归档并清理本轮QA：** r1–r8包、重复r9载荷/权重/分片、14旧环境与临时构建已清理，C盘空闲实增204.51GB（190.46GiB）。保留r9 Setup/证据、实际安装及16有效模型/6当前运行库；清理后6环境检查及安装版SenseVoice/Nemotron/Canary抽测PASS，包哈希不变。历史archive302个逐SHA认证重复副本已删，唯一恢复卷保留；360个Windows占用字体160.53MB移入归档，未强制解锁。计划按用户要求转completed，Omni/DPI未过项仍在KNOWN_ISSUES。详见[清理与恢复映射](../../../archive/2026-09-28-installer-models-qa/README.md)。

> **2026-09-27 Windows 模型与小屏实机验收 r9 独立 QA 包（次日凌晨归档）：** 实际工坊13本地条目/16资源全部完成本轮冷下载，共78,766,011,396 bytes；最终安装版12项加载、真实样本任务、重启复用PASS，Omni仅权重PASS，原生Windows推理因fairseq2支持限制BLOCKED。无uv/Git/开发Python的Windows11来宾中，r9 Setup安装、首次启动、SenseVoice冷准备183.453秒及真实文本、重开复用PASS。固定uv/Python与分角色运行库、80个官方哈希wheels、清单缺项/错误哈希、阶段误报、恢复锁、GLM/Canary/Nemotron生产调用均已实测修复。原VM3638×1893/300%实际Qt1213×583，原生鼠标保存/移动/缩放/关闭PASS；指定显示矩阵6/9 PASS，1366×768/150%及1280×720/125%、150%未实际应用，NOT VERIFIED。宿主与原VM各337项UI检查、工程保存重开、r9暂停续传及7项隔离故障注入PASS；合成短语音不外推识别质量/长期稳定。独立包`dist/installer-models-qa-20260927-r9`，Setup SHA `f9e4a730…11728`，SourceSHA `d419dbb8…92ccf8`，EXE `2dbc6691…c2d3`，Build Truth890输入/879原文件/464编译模块零差异；日常版本、正式缓存、宿主显示/代理/PATH均未改。逐模型CSV/JSON、原始日志、VM截图及完整身份见[验收档案](2026-09-27-installer-models-small-screen-qa/README.md)、[归档计划及开放项](../../exec-plans/completed/2026-09-27-installer-models-small-screen-qa.md)、[ADR0073](../../adr/0073-managed-model-preparation-and-bounded-dialogs.md)。

> **2026-09-27 工程字幕隔离修复、日常入口与Setup内测版交付：** 0.2.6-test.1已成为根日常入口，原完整程序保留在dist/daily-before-0.2.6-test.1-20260927/2ByteASR。真实日志/像素反例定位到直接mpv发布者绕过GUI登记，以及QLabel.clear未清内部source/snapshot导致同cue id重新显示旧字；现强制清保留slot、撤销所有发布者与LIVE绘制，ASS队列身份绑定工程会话。39项定向单测，源码/最终EXE各61项工程隔离，源码/日常根入口/安装版各67项采用编辑缩放保存重开导出，安装目录空profile/仅系统PATH59项通过；三个最终影片全解码。16262文件安装/日常载荷SHA全一致；Setup新装/升级/卸载exit0且5类用户文件保留，审计注册项清除。Setup约533MiB，内置完整GUI/播放器/字效运行时，不含模型/账户/用户工程；模型按需配置。最终EXE SHA `6d94dae4…`、SourceSHA `2fe254a5…`、Setup SHA `4935816f…`，Build Truth876输入/462编译/865原文件零差异。包`dist/2ByteASR-Setup-0.2.6-test.1.exe`及测试说明/校验和/验收JSON已生成。0新供应商调用；仅同机隔离验收，不冒称其它硬件或模型推理通过。详见[完成计划](../../exec-plans/completed/2026-09-27-project-isolation-daily-setup.md)、[ADR0072](../../adr/0072-project-pixel-lifetime-and-frozen-setup.md)。

> **2026-09-27 五灯释放端板采用、缩放与文字精修已交付独立EXE。** 候选明确采用后自动校验并绑定当前字幕，可撤销；右侧应用独占整行，状态取真实cue，失效目标可重试。HTML对象角点整体等比缩放/拖动复用现有placement，保留改字；纯cue透明30fps缓存扩至显式MotionSpec主题，准备进度可见。“本地精修文字”保存原稿/修订/回执，去掉原正文-2.2°静态倾斜，收敛入场回弹，保留端板/五灯/旗帜/碳纹，增强金属字面。源码与最终EXE各67项普通Studio采用/本地精修/手柄/正反seek/保存重开/播放/生产导出通过，1.4/2/6秒21项矩阵通过；13项最终专项单测和8段完整媒体解码通过。既有两条scope测试失败在入口基线复现。相同修订稿HTML更新中位74.30ms、p95 97.11ms；缓存31.43/53.32ms，非物理显示FPS承诺。首次6秒缓存12.52秒；透明ProRes4444实测11.73MB/额外编码0.47秒，因此默认保留可编辑对象，不自动冻结MOV。严格像素等价仍未通过：clip边缘≤1px/全幅0.104%抗锯齿差异，姿态与范围门分列。Build Truth 873输入/862原文件/461编译模块/7主题资源零差异，EXE `4961d179…432eb5`，Source `e457fdbb…fa0`。入口 `dist/candidate-theme-usability-20260927/2ByteASR/2ByteASR.exe`，同级preview有1倍速前后对照、修订档案与完整说明；日常根入口未替换。真实保存候选回放、本地修订，新模型调用0；原档案哈希未变，既有工作保留，外部agy/用户审美未签收。见[完成计划](../../exec-plans/completed/2026-09-27-theme-adoption-preview-scale.md)、[ADR0071](../../adr/0071-editable-theme-scale-and-general-cue-proxies.md)。

> **2026-09-27 主题任务真实进度、有界恢复与共享动画时钟已交付独立候选。** 同一任务绝对总时限/默认两次恢复贯穿搜索、方向、源码、补全与渲染；普通按钮不再硬写零恢复，DeepSeek 原始工件请求明确关闭重复思考。界面每秒更新真实计时、正文活动、恢复次数和终态，公开摘要按接口能力展示，隐藏推理不显示不留存。艺术指导按主题精简，通用请求不注入冰/CRT/Noita配方，合法GSAP缓动及字形配置保留；逆向seek旧栅格与v2尾帧清场修正。实际DeepSeek两主题共8请求（5生成/3修复，含另获批补全1次）；模型原稿审美未通过，最终作品明确为本地修订，非自动模板或一次生成成功。两主题1.4/2/6秒42项渲染检查、真实Qt9项状态检查、源码每主题50项和最终EXE50项采用/编辑/保存重开/播放/导出通过，三段6秒720p成片全解码无错；工作台实测帧通知约24fps。定向98/84/最后23项分组通过（有重叠）。Build Truth 869输入/858原文件/458编译模块零差异，EXE `e2924e09…65fb9b`、Source `d5a08dd0…334f7d`。入口 `dist/candidate-theme-recovery-20260927/2ByteASR/2ByteASR.exe`，同级 `preview/index.html` 有原稿/修订差异/长短动画/失败记录；日常仍为Noita r3，保护的静态/CRT相关源码字节一致。已返回用量90807tokens，超时缺失用量、金额未知；agy无认证，未获外部或用户审美签收。共享既有脏修改保留，本轮增量独立存tmp。见[完成计划](../../exec-plans/completed/2026-09-27-theme-progress-recovery.md)、[ADR0070](../../adr/0070-shared-design-budget-and-honest-progress.md)。

> **2026-09-27 候选工作台主题/播放与主题创作规则已交付独立候选。** 固定浅色QSS改为语义主题色并支持已打开窗口换肤；图标播放、就绪自动循环、作品点击暂停/继续、进度条绝对点击/拖动/键盘定位、入退场选段循环接通。两份项目审美skill与随包副本、抽象/材质指导、实际规划/实现提示及house style统一为主题先行，不再全局强制厚框或禁止主题具象符号；新增塞尔达/赛尔达/薩爾達/Zelda专属指导。15项定向测试、9项headed交互门、5主题/3宽度截图与本地原创6秒/1.5秒动画验证通过；源码和新EXE各41项普通Studio导入/编辑/恢复/保存重开/1080p导出通过，两成片完整解码无错。Build Truth 866输入/855原文件/457编译模块零差异，EXE `81664a3b…bbd86`、Source `ea05f262…7a39db`。交付 `dist/candidate-theme-20260927/2ByteASR/2ByteASR.exe`，预览 `preview/index.html`；日常根入口仍为旧Noita包。新外部模型调用0，agy未登录未完成图审；本地示例不等同模型生成质量或用户美术签收。补充回归49通过/5既有失败（修改前相关模块复现）。共享模块既有未提交更改保留，本轮基线与增量独立存tmp。见[完成计划](../../exec-plans/completed/2026-09-27-candidate-theme-identity-motion.md)。

> **2026-09-26 Noita r3 已接入日常入口，dist/tmp归档清理完成。** 继续使用根 `2ByteASR.exe` / `.bat`；完整运行包 `noita-focus-daily-20260926`（EXE SHA `f7ae4068…e5d304`、source SHA `dfed2d66…92fd`）。提升前后及清理后Build Truth均零差异（863输入/852原文件/456编译模块/7主题资源）。独立候选和根入口各51项普通UI检查，清理后43项导入/采用/编辑/保存重开/导出及6秒720p/180帧完整解码通过，0供应商调用。112万历史文件去重归档为5卷14.24GiB，全量解压CRC/SHA与原件集合核验通过；451个计划项已离开dist/tmp，系统锁定字体残余转入归档，未改系统服务。dist/tmp现约4.26GiB，C盘可用空间增加约123GiB；保留当前示例、实际引用资源与最新验收。根启动器未改，原reports内容一致，旧日常完整保存在 `archive/2026-09-26-daily-noita-cleanup/daily-before-20260926`；[恢复说明](../../../archive/2026-09-26-daily-noita-cleanup/README.md)、[完成计划](../../exec-plans/completed/2026-09-26-daily-noita-and-artifact-cleanup.md)。下方“未替换日常EXE”及旧dist/tmp路径为历史状态；已归档路径可按README恢复。

> **2026-09-26 Noita 聚焦工作台与可读像素节奏 r3，源码交付已验证。** 严格保留 v8 静态 HTML/CSS/字体/配色/框/药剂符印；顶部三候选胶片条、唯一大预览、轻量 tabs 与固定采用，运行详情下沉记录。同1120×760窗口主预览面积增加45%；720/900/1120、175%缩放及实际切换/采用通过。新v10显式时长策略：>3秒560/460ms，1.8–3秒320/280ms，短句最多110/110ms，≤260ms直接阅读；真实底板、细字面、图标分层建立，退出先灭能量再空间解体。224ms（40%入口）字面亮色参考匹配99.7%，只作图像辅助证据。三方向三档真实影片、透明末帧、正反seek和30fps代理均通过；四版式20次挂载无复制正文/图层泄漏。工作台改播24fps透明PNG，完整一轮实测149次帧通知，p95 47ms/max63ms，非物理屏幕帧率保证。60项定向测试，普通Studio43项编辑/采用/保存重开/生产导出，独立启动器五cue/三样式加载及正常关闭通过。新增供应商生成调用0；外部agy图审被自动审批拒绝未发送，本地检查不冒充外部审美签收。较短cue与小尺寸像素表现保留折中；日常EXE未替换，旧r2保留。入口 `dist/2ByteASR-Noita-Focus-20260926-r3/index.html`；[验收与限制](../../exec-plans/completed/2026-09-26-noita-focus-choreography.md)、[ADR0069](../../adr/0069-readable-source-pixel-timing.md)。

> **2026-09-26 RIG恢复、候选工作台与Noita像素进退场（源码r2验收通过）：** 截图对应真实RIG任务973.578秒返回完整实现，5处轨级transformOrigin违反契约，旧诊断丢路径导致两次已建立的恢复任务本地拒绝。现保留原请求/响应，精确归位origin、统一同文本装饰副本换行几何后，普通Studio恢复/采用/保存重开/6秒720p导出59项通过。任务状态分本地/传输/正文/制作，无证据的远端进度保持未知；显式恢复按产物分流、有尝试身份及版本保护，每次最多1个远端请求。候选改为紧凑列表、唯一预览、分区详情及固定主操作。Noita v9复用认可v8静态源码，新增炼金/矿物/符印三种真实字框SourceGraphic像素轨，共用原时钟与PNG代理；24fps长短电影末帧、30fps代理/source、读态v8像素一致、正反seek及编辑源往返通过。此前103项定向回归通过，本次追加末帧回归后pixel/workbench17项通过；3项既有测试失败已用修改前模块复现。用户新授权后，DeepSeek deepseek-v4-pro、agy gemini-3.8-flash-high（本机映射，不能认定上游Google身份）、Grok grok-4.7各1次真实调用成功，请求耗时15.125/72.641/49.390s、repair/redo/retry=0；三家返回组件定义，原响应与本地末帧时序修订分列，未冒称新HTML或原样完美输出。Grok报告费用$0.01546592，其余未提供。真实来源衍生候选1.5秒普通UI两进程43项、45帧生产导出通过；本地三组fixture另列。启动器退出超时由线程栈定位为验收脚本多传QApplication.exec参数，修脚本后四组加载及exit0通过，产品关闭代码未改。r2交付14段电影全解码无错，原用户设置/历史响应/旧r1保留，日常EXE未替换；物理显示帧率及用户美术签收不在通过声明内。交付 `dist/2ByteASR-RIG-Pixel-20260926-r2/index.html`，三家证据见 `providers/index.html`；见[完成计划](../../exec-plans/completed/2026-09-26-rig-recovery-pixel-workbench.md)、[机制研究](../../design/source-pixel-motion.md)、[ADR0068](../../adr/0068-source-pixel-motion-and-candidate-attempts.md)。

> **2026-09-26 Noita可读字幕与透明代理（源码候选）：** 已查看Noita官网实机及法杖UI参考，原创v8提供石板/卷轴/炼金铭牌/警示符四方向，正式炼金铭牌采用实心像素中文、稳定深底、药瓶与刻符局部动作，1套字/21轨/无SVG滤镜；参考、提示与组件分节协议接通。Studio已采用的Noita纯cue主题后台生成30fps透明PNG，原HTML/MotionSpec保留，播放优先代理、暂停精确seek仍HTML、导出完整源码；草稿640/标准960/完整1280，缓存按源码/字体/文案/时长/位置/画幅/运行时失效。真实源码Studio两进程71项通过：普通请求协议本地fixture、候选播放采用、改中文英数、undo/redo/恢复、入库、保存重开及6秒1080p180帧生产导出，全解码无错；外部模型新调用0，不冒称模型新作或用户审美签收。最终同机960暖HTML中位：旧冰76.77ms、Noita61.38ms；代理worker更新中位31.18/p95 47.24/max59.93ms，首建6秒缓存11.45秒，不等同显示器30/60fps。7个源/缓存采样点完全一致，另次逆seek有≤1色阶少量边缘差。交付 `dist/2ByteASR Noita字幕源码候选 20260926/index.html`、独立源码Studio启动器、四归档/工程/完整源码/透明序列。最长15秒cue、512MiB盘预算，未就绪/失败仍HTML，尚无缓存清理UI；背景审查为官方静态截图合成样片，不是移动实机录像。日常EXE/用户数据未替换。见[完成计划](../../exec-plans/completed/2026-09-26-noita-readable-caption.md)与[ADR0067](../../adr/0067-editable-caption-source-and-disposable-proxies.md)。

> **2026-09-26 冰中封字与真实生成接入（源码候选）：** 冰组件v7把同空间的厚度、字面、独立阴影、前壳/霜/裂纹放入12个携字片组；取消中心横展与通栏扫光，阅读期整组轻颤/短颤，长短cue删次要事件保阅读。MotionSpec v2新增确定性wiggle/minCueMs，经原GSAP属性setter支持suppressEvents seek，原v6/已展开主题保留。旧版阴影覆盖已由真实computed style与关阴影诊断复现。最终本地及真实模型参数本地修订的6秒/1.5秒电影实际尾编码源帧alpha=0，多背景/分层/换句及三处预览导出一致已验证；随机seek仍有≤1通道的极小边缘栅格差，不称严格全像素相同。DeepSeek V4 Pro共两次授权新请求：规划5394、实现13366 tokens，repair/redo=0，供应商未返金额；实现返回v7组件定义，原响应/原展开与尾帧修订后本地重编译明确分列，没有声称模型训练。实际源码Studio最后两进程均正常完成，采用、改中文、普通句接续、恢复/撤销恢复、主题入库、工程保存重开及6秒1080p30fps导出通过；恢复过程另修复旧live生命周期/已隐藏canvas残留slot，未放宽身份门。候选入口 `dist/2ByteASR 冰中封字源码候选 20260926/index.html`，独立源码启动器旁置；日常EXE和用户已采用设计未覆盖，未构建新EXE。LIVE复杂SVG存在帧耗时限制，成片帧率不代表实时播放帧率；美学由用户实际查看。见[本轮计划](../../exec-plans/completed/2026-09-26-encased-ice-reusable-motion.md)与[ADR0066](../../adr/0066-encased-material-and-deterministic-wiggle.md)。

> **2026-09-25 纯字幕预览与冰川材质最终r3已交付：** 候选/放大/长短电影默认中性底字幕，视频叠加为辅助；ASS事件及Qt镜像不再为Web特效占普通字，未就绪隐藏并继续预热。读图追加定位并修复了边界清场后active图层残留使下一句普通字幕不可见的问题。冰组件v6增加厚冰切面、局部霜裂、实心冰刻字、结晶/持续冷光/裂散，四个外部项目经验进入随包指导与提示。本轮为Codex原创重做与本地HTTP fixture验证，外部模型新调用0，旧稿保留。192项定向回归/27项浏览器渲染检查通过，另1个旧提示词逐字断言在基线亦失败。最终相同SourceSHA的源码与EXE各57项真实UI检查通过，直接审查mpv主题/后续普通字像素、保存重开和3秒1080p90帧导出，全解码无错。独立入口 `dist/2ByteASR 冰川材质与纯字幕预览 20260925-r3/2ByteASR/2ByteASR.exe`；SourceSHA `83a95d8e…`、EXE `383cfbbc…`，850输入/839原文件/449编译模块Build Truth零差异。日常入口及用户数据未改，审美由用户实际查看；本轮22文件增量补丁与基线独立保存，既有未提交工作保留。见[完成计划](../../exec-plans/completed/2026-09-25-subject-preview-ice-material.md)、[ADR0065](../../adr/0065-authored-first-frame-and-subject-preview.md)。下方“叠加优先、普通镜像垫底”均为旧策略。

> **2026-09-25 持续动效与应用内自救候选已交付：** v5字幕以工程时钟持续扫描/颗粒/微浮动/foil，新增可独立组合的CRT通电压线、计分冲击结算与封套双向遮罩；参考转向视频转场插件。阶段哈希检查点、半截HTML尾部续写、缺动效补全、零正文自动一次紧凑再通信已接入；失败卡片区分继续、补实现、重建预览和从说明重建。133项定向测试、三套102项完整渲染检查通过。最终EXE内半截HTML、缺动效+零调用预览重建、两次空正文后手动续救，三案均完成候选播放/采用/保存重开/1080p导出（146项UI检查；本地HTTP故障注入，程序驱动真实界面，非真人亲验）。DeepSeek V4 Pro一次新生成三份v5定义，34.375秒/7271tokens，另列为模型新作。独立包 `dist/2ByteASR 持续动效与自救候选 20260925/2ByteASR/2ByteASR.exe`；EXE `9f541108…`、SourceSHA `f7210014…`，846输入/447编译模块/835原文件Build Truth差异0。agy认证失效后直接读图，三套6秒/1.5秒样片与可导入主题随包。原日常及旧作品不迁移；既有未提交工作保留。见[完成计划](../../exec-plans/completed/2026-09-25-living-caption-self-recovery.md)和[ADR0064](../../adr/0064-living-motion-and-bounded-completion.md)。以下“自动修复默认0/阅读期一次”属于旧策略。

> **2026-09-25 搜索、字效与恢复候选：** 新规划前有界公开查询/官方正文核验与真实回执，v4字内CRT/倍率立体字/foil及主题进退场，原分节前缀哈希保护与缺节补全、完整源码零调用复验、零正文实情提示、主预览与补充失败分离已落地。原“粗粝岩刻”实现395.032秒后length且正文0字（整轮435.297秒），没有HTML可恢复；未以放宽采用门伪造完成。85项定向回归通过；两次DeepSeek V4 Pro各返回3份新组件定义（66.594秒/9864 tokens、40.250秒/7052 tokens），最终取第二轮原定义并零调用展开宿主字色修正版。应用RSS无相关结果，官方Press Kit/Libretro正文读取成功，明确published_pages_only；浏览器另有真实搜索与取样。独立包 `dist/2ByteASR 字效与恢复候选 20260925/2ByteASR/2ByteASR.exe`，EXE 7dc0750f…、SourceSHA 92be0ef7…，843输入/445编译模块Build Truth零差异；最终EXE三稿恢复、B独立采用/保存/重开/播放seek/3秒1080p90帧导出59门通过、全解码无错、用户设置未变。三款长短电影已播放；本地压力样例B七个严格seek门仍有底边单行栅格差，节点几何一致，未签全通过或用户审美。日常/旧候选未覆盖。详见[完成计划](../../exec-plans/completed/2026-09-25-reference-type-recovery.md)与[ADR0063](../../adr/0063-caption-reference-and-source-recovery.md)。

> **2026-09-25 Balatro 字幕机制：** 已按实际官方卡面/效果框/红蓝数值/稀有度/foil取样，实现概念化 UI 默认指导、四别名路由、版本化参考与输入来源、五轴卡牌组件v3、分层进出场与一次阅读期反光、6秒/1.5秒候选播放。DeepSeek V4 Pro 本轮1次真实请求返回3份新组件定义（8181 tokens，repair/redo=0）；不是3次完整源码新生成，模型收到观察文字而未附图。模型三稿与本地样例分开，游戏叠加页 `tmp/balatro-ui-20260925/review/index.html` 可实际播放。首版EXE发现保存3稿被当前1稿默认截断，已修正为保留原任务数量及原源码，最终99项定向回归通过；独立r2三稿恢复与A采用/保存重开/播放seek/3秒1080p90帧导出59项通过，全解码无错，用户设置未改。交付 `dist/2ByteASR Balatro字幕候选 20260925/2ByteASR/2ByteASR.exe`，SourceSHA ff7ac43c… / EXE a898cc97…；840输入、442编译模块Build Truth零差异。严格seek仍有极小边缘栅格差异，未签全通过；扩展回归1条旧提示词逐字断言在修改前备份亦失败。详见[本轮计划](../../exec-plans/completed/2026-09-25-balatro-caption-language.md)。

> 2026-09-25 字幕预算与日常EXE：原失败A18339估算输入，最终r4紧凑8066，同16404产品限额。v2背景/边框/字面/主题动作组件与单稿恢复已打包并安全提升日常，SourceSHA ddb5618b…/EXE44a3ae64…，旧包完整回退保留，根启动器已确认加载新构建。唯一授权Grok4.7 A耗1027.437秒完整返回，独立采用/Studio/保存重开/3秒导出通过；但左上大框和挤压进退场不达视觉目标，未审美签收。r4补清阶段比例和宿主坐标，未再消费额度，所以下一次新生成质量尚未验证。详见[当前plan](../../exec-plans/active/2026-09-25-caption-budget-artwork-delivery.md)。

**2026-09-25 抽象文字优先生成机制已完成源码技术验证，未打包/未做新模型生成：** 原骑士稿的9条运动在原成功输出中已经只控制板/骑士/压痕，CSS与MotionSpec未被编译丢失；旧提示仍强制角色/厚框是已确认的默认方向问题。现默认1完整稿，可选一次设计请求的3组件草案或有界并发3完整稿；源码分节与完整终态保留，新增独立组合组件/MotionSpec v2字组错峰、关键词进退场、短cue稳定阅读、真实字体回执和阶段耗时，默认自动修复0且不隐式收费图审。候选先看游戏叠加比例、简述和播放，技术通过可独立采用，审美建议不阻断。最终121项定向回归通过；三组合75项、最终源码能力/连续cue/seek37项、标点换行后运动21项，以及真实源码Studio普通入口/保存重开/3秒90帧短片导出47项通过。本机HTTP fixture仅2次本地调用，外部模型0；完整动画约37.858秒就绪，其中预览37.688秒，不能外推供应商耗时。已保存旧trace显示首正文1197.235秒、完整实现1256.156秒，内部推理/排队未知，不能归因于JSON修复。用户原未提交工作及附件保留，既有EXE不变；新模型品质与用户审美签收仍开放，详见[活动计划/复现/证据](../../exec-plans/active/2026-09-25-abstract-caption-generation.md)、[ADR0061](../../adr/0061-abstract-caption-components-and-motion-v2.md)。额外字体测试1项因既有许可证LF/CRLF副本差异失败，未顺带修改资源。

**2026-09-25 作品直出与说话人闭环独立候选已交付：** `dist/2ByteASR 作品与说话人候选 20260925-r2/2ByteASR/2ByteASR.exe`，0.2.5 / artifact-speaker-candidate-r2，EXE SHA `a9621d066bf065487a17218f273aec9799a0aefe4ce029f8afa2cefcde5c3427`，SourceSHA `b54f7d41fc651492d1afb1db9c41e2ab47787682870e643cb859a7a0386fa34b`，825输入/814原文件/437嵌入模块Build Truth零差异。73e1…首错为方向规划业务JSON的无键对象/多余数组闭合，外层4021事件完整，未进入源码实现；短方向、原文源码工件和程序序列化已落地，完整终态/归属/安全/正文/时间/预览指纹保护保留。新增授权1次Grok4.7新整稿成功（$0.19064548、1256秒），首版采用暴露三稿硬拦，r2改为单稿独立校验后原样继续本轮新源码，14份预览哈希一致；最终包预览/采用/播放seek/保存样式和工程/重开/1080p30fps6秒180帧导出全解码通过，不将本地接续称为再次新调用。最终Nemotron真实worker PID243196，既有v6/CUDA/18秒1799帧非缓存，实际文字与时间编辑→主播选择→撤销重做→保存重开→合并与分轨SRT/ASS、关闭后无派发及无旧主播空轨，46项通过、正常退出0。既有木刻主题导入/保存重开/导出另行通过；单样本不代表多人准确率，用户审美未签收。旧入口/旧包哈希不变，未重装；既有词库/跨工程/音频修复保留。见[完成计划](../../exec-plans/completed/2026-09-24-artifact-speaker-closure.md)、[修复摘要](../../../dist/2ByteASR%20作品与说话人候选%2020260925-r2/修复摘要.md)、[证据索引](../../../dist/2ByteASR%20作品与说话人候选%2020260925-r2/证据索引.md)。

**2026-09-24 实施候选已交付，AI验收与真人听感仍开放（取代下方历史 r2 的“Nemotron 未安装”现状）：** 唯一新入口 `dist/2ByteASR 实施候选 20260924/2ByteASR/2ByteASR.exe`，0.2.5 / implementation-candidate，SourceSHA `b42759dcd6632cacfeb641e4deda94173a0e5511f347ac02bd4fe7b5eb048d0b`，EXE SHA `0280abb740eadb0f1f30c3b7f6e21bd13ff90c4b06b3bd54c64217b08218aa75`；821输入/810原文件/434嵌入模块Build Truth零差异，未替换日常入口、未提交。最终同身份三DPI词库布局36状态/81交互及选择18项通过；最新2.617秒任务为4次HTTP200/0模型，2166资源键去重2034，冷/热/刷新实际请求4/0/4，覆盖范围与模型参与分开。Nemotron私有v6环境和严格revision权重已安装，普通工坊18秒本地人声CUDA独立worker1799帧、关闭重开均通过，旧环境保留。等有效倍率音轨共同atempo修复双轨相位抵消；最终8连续案121项、17过渡238项通过，三组完整2×设备前PCM匹配且原生消费到尾。系统会话多为静音、切换只有终点快照，不能签收外放音质或切换瞬间；单轨真人听感仍开放。e375 JSON首错及16K契约已修，旧A/C原样回放通过；**两次新Grok授权已用完，词库补充184秒空闲超时、新整稿约900秒总预算超时，均无有效模型结果，未追加调用、费用未知，新稿采用/重开/导出未通过。** 词库首次本地拒绝发生在发送前，单列而不计实际调用。见[实施计划](../../exec-plans/active/2026-09-24-implementation-layout-nemotron-audio.md)、[五项修复摘要](../../../dist/2ByteASR%20实施候选%20260924/修复摘要.md)与[证据索引](../../../dist/2ByteASR%20实施候选%20260924/证据索引.md)。计划因未通过项保留active。

**2026-09-24 建库/预算修复与四后端独立 r2 候选已交付，真实模型质量门仍开放：** `dist/asr-backends-20260924-candidate-r2/2ByteASR/2ByteASR.exe`，0.2.5 / asr-backends-candidate-r2，SourceSHA `ec0a246d1f6f59f31aac0e4809586f0ef3828dc9fcd96965b656d6f466b5b3eb`，EXE SHA `d4d4698b05a9a43d7c6f341849be84f34dde959d96d3c1811a4d3d560e4dc9c1`；815输入/804原文件/429编译模块Build Truth零差异。Minecraft空核对不再称覆盖，真实官方Java来源2034候选、社区8来源失败，partial/全游戏分母未知。Grok预算前移除重复Schema、保存参考哈希恢复；原生Schema失败不会再误报终态冲突或提前签成功。当前授权5调用中A失败（HTML9095>8192）、B整体超时取消，C在r2实际1478.907秒后也因HTML超长失败；源码回传专项授权后A定点修复548.610秒成功，HTML9095→6368；最终r2预览/采用/播放seek/保存重开/1080p6秒180帧完整解码通过。共4/5应用调用，已知费用$0.50945056+B未知，剩余1次未用。A初始源码来自本轮d4包，最终r2的新模型修复闭环与旧主题回放分列；全新整稿同r2闭环和三稿美术仍未过。可选Nemotron worker与Spark V2 WSS、Qwen3.1 Flash HTTP/SSE、Filetrans异步路径已接入，本地契约验证通过；尚未下载Nemotron依赖/模型、未新云ASR调用或真实模型质量验收。日常包/用户数据未改，没有提交。2×发闷/音画同步继续开放。见[完成计划](../../exec-plans/active/2026-09-24-glossary-budget-asr-backends.md)。

**2026-09-24 r5用户验收后定向修复候选已交付，未提升日常：** 唯一入口 `dist/r5-repair-20260924-candidate/2ByteASR/2ByteASR.exe`，0.2.5 / r5-repair-candidate，SourceSHA `1c8794975675bab44aaa5210e096e82ac14277573783fc519503eb81f806beb2`，EXE SHA `0e0b9d4a6868f220cfca1eec48e55ff3121b58f2f2c0893f0f205289220b3fc7`，仍HEAD4d142e08/dirty，按要求不提交。生产修改HTTP CA解析/诊断、CLI首事件/空闲/总预算与消费错误、Grok真实工具回执、可折叠任务过程、音频帧对齐/Int32转换/无AV映射线程启动及主动声音标记。同最终EXE模型新列表/TLS正反例、DeepSeek固定短句、Grok2次搜索16来源成功；授权恰6调用，无修稿。**新三稿技术/预览全部未过、Minecraft分类403候选0、历史TLS根因未复现、2×真人发闷与4×同步仍开放。** 三组完整199.867秒源段2×，混音前同参数参考与Qt提交PCM逐样本一致，不当作实际设备听感通过。120项定向测试+音频恢复、152项跨工程检查、1200候选真实事件通过；旧合格主题零调用采用/保存/重开/6秒导出通过。805输入/794原文件/422编译模块Build Truth零差异，保护清单15项哈希不变。见[完成计划](../../exec-plans/active/2026-09-24-r5-network-cli-audio-repair.md)、[修复报告](2026-09-24-r5-network-cli-audio-repair.md)、[ADR0057](../../adr/0057-public-execution-receipts-and-network-trust.md)。

**2026-09-24 四项用户反馈已有独立 r5 候选，未提升日常：** `dist/workflow-feedback-20260924 candidate-r5/2ByteASR/2ByteASR.exe`，0.2.5 / workflow-candidate，HEAD `4d142e08d0fe3188830b4d027537b0fe581b63f7` / dirty=true（用户明确不提交）。SourceSHA `2f2f60bba9cf19669bbf17fa68eb3604b6f903f89f9a7e60587798111811f77a`，EXE SHA `b9b34c8b09094505014d2a9e7f516fc48d92edbb167859e775b9dddf232830da`。798输入/787原文件/416编译模块/1spec/4主题资源Build Truth零差异。

- **持续音频未关闭：** 最终r5有13组完成采样。199.867秒真实素材4×完整到尾（每组49.96675秒设备前PCM），1/1.5/2×两轨各60秒，宽频4×单轨/合法同源双clip各70秒；贡献者、倍率、连续代次与端点稳定，欠载0。同路径合法双clip仍混音，早晚RMS约单轨2倍。实际保存工程V1隐藏但A1/A2均未静音，生产图解析两路；不能外推截图瞬间或排除真正单轨问题。mpv无音频输出，FFmpeg连续atempo处理，未改音频引擎/默认降级。首批真实素材出现约4.7秒源时间的渐进音画偏差；触发变闷时长、根因、硬件听感及同步合格仍未知。14次切换只证明终点路由，不证明切换瞬间音质；设备会话音量变化与PCM采样边界均已记录。
- **AI功能闭环成立，审美分开：** 原三个DeepSeek失败稿已离线定点回放。授权4次生成+2次局修，实际4+1；本轮新请求`779300de1bd54ffeb07478bba28b5036`在r4取得三稿有效细节/6秒动画，B正常采用/保存/重开/导出。r5仅更新两个验收模块，所有生产源码/编译内容与r4相同；r5零新增调用恢复本轮新稿并复验闭环。导出读图发现B装饰性重复文字重影，局部移除该重复节点、保留原CSS阴影与框体/角色/全部动效后，同一r5普通导入/采用/LIVE/6秒播放/seek/保存重开/6秒180帧完整解码通过。此为AI新稿本地修正版，不冒称新模型响应；A/C及B退场末段纹理仍有美术不足，未签真人满意。
- **核心覆盖部分改善：** 原60为19角色+41整页title（40装备误归其他+1导航），不是60硬上限。结构化分类/角色技能、continuation与子分类续跑、来源冷却和默认核心已改。在线有界续跑64（19角色+4技能+41旧其他）；保存真实网页离线回放68（19角色+8技能+40装备+1待判断），默认27核心，装备可选。角色数量未增加，19/19仅所见社区目录；来源567/403、官方全名册及别名/机制等缺口仍开放，未改用户词库。
- **整行/批量交互通过独立桌面验证：** r5的1200条合成候选+68条真实映射18项检查通过，批量三次更新23.64ms；鼠标行/checkbox/真实链接/拖动/修饰键/Space/Ctrl+A与稳定ID范围分开核验。源码150项定向测试及链接事件所在文件4项通过，不当四场景汇总验收。用户已通过的A→库→B首暂停帧在r5本轮152项相关回归中保留，短音频回归不用于质量签收。

根启动器、日常EXE/metadata、r3、实际原工程最终哈希不变；没有提交/推送、用户词库写入或媒体外发。新候选外层`README-工作流候选.md`与`evidence/索引.md`附少量试听/视频/PNG及来源。详见[本轮活动计划](../../exec-plans/active/2026-09-24-workflow-audio-design-glossary.md)，因音频根因/同步、全库覆盖与真人验收未关闭，计划仍在active。

**2026-09-23 工作流六组生产修复已交付独立 r3 候选（未提升日常）：** `dist/workflow-fixes-20260923 candidate-r3/2ByteASR/2ByteASR.exe`，0.2.5 / `890393d` / workflow-candidate。实际反馈运行的是上轮release-blocker候选，未归咎于日常旧版。跨工程ASS事件绑定、库封面缓存与文件版本、投影cue设计快照、V2重复解码、实际识别方案记忆、术语真实来源与部分结果保护已改。r2真实视频通过后测试音暴露同媒体重载删除已卸载字幕ID的竞态，已补修复前失败回归并另建r3。29文件229项定向回归通过；最终同一EXE真实双视频152门、合成双音152门及20组FFT、前轮离屏15门通过。Build Truth 790输入/779原文件/414编译模块零差异，SourceSHA `e3efac44…153e5fcc`，EXE SHA `97ee7c3b…38b92e43`。

**未关闭：** 异环真实搜索收到回执，API曾返回22标题；最终过滤对该响应的19名有效角色回放19/19，但后续来源567/正文无有效目录，技能与道具覆盖未通过。正常UI真实Grok设计请求180秒total_timeout，生成→预览→应用→重开未通过；人工桌面与听音不代签。没有应用术语、改用户工程或更换供应商；日常EXE/根启动器/默认包及上轮候选哈希不变。详见[本轮完整修复、证据和开放项](../../exec-plans/active/2026-09-23-workflow-fixes.md)、[ADR0056](../../adr/0056-workflow-selection-and-source-evidence.md)。

**2026-09-23 发布阻断七项源码修复已有独立候选：** A02/A01/G02/D01/D03/G03/G01 均有生产改动与修复前失败证据，最终65项定向回归通过；不称全仓库suite通过。`dist/release-blockers-20260923 candidate/2ByteASR/2ByteASR.exe` 为0.2.5/3b4cc68，Build Truth零差异（787输入/776原文件/412编译模块），EXE SHA `c9a17ee8…12f0a13`，SourceSHA `bffe036b…991db6a`。候选进程内15项离屏冒烟exit0；候选自带浏览器LIVE/still/单段/分段完整解码且回环0请求，最终合成冷/热/非零起点9像素门通过。**真实桌面未验收；系统Chrome字体参考在深层隔离profile驻留的环境复核仍开放。** 日常EXE、根启动器、默认包metadata前后哈希一致，未提升。详见 [本轮计划及完整身份](../../exec-plans/active/2026-09-23-release-blocker-fixes.md)、[ADR0055](../../adr/0055-release-blocker-ownership-and-resource-boundaries.md)。

**2026-09-23 工坊语义、E 播放头编辑与完成提醒已接入日常 0.2.5 / bc9b98a。** 继续运行根 `2ByteASR.exe`，实际转交 `dist/2ByteASR/2ByteASR.exe`；独立包 `dist/workshop-playhead-20260923/2ByteASR` 仍保留。普通模式 E 按播放头选字幕并暂停，空白不编辑旧选择，复核与双击保留显式目标；成功发布成片后一次提示音/任务栏/托盘提醒。工坊按任务命名指标，补工作方式/最多五标签/大小与速度说明；Canary显示英语参考分且明示不支持中文，Omni准确度和Aligner速度无数据不画空条；有来源的数字与约数保留，修复缩放后依据退回占位文案。161项定向测试、源码/最终EXE各42项正常UI检查、warm/plum截图及6秒成片完整解码通过；冻结压制0.968秒、提醒调用一次。780输入/769原文件/409编译模块Build Truth无差异；自动审批拒绝agy外发，已本地读图。请求760px矮窗实际受宿主约束为1049px，未代签760px验收；系统音与气泡未做人类感知确认。详见[交付说明与完整证据](../../exec-plans/completed/2026-09-23-workshop-playhead-completion.md)。

用户后续明确要求“换到日常入口吧”：16,463 文件完整副本逐文件 SHA256 一致后整体提升，旧 0.2.4 保存在 `dist/before-workshop-playhead-20260923-2ba8ea4/2ByteASR`，根启动器哈希不变。安装后 Build Truth 零差异；原根入口启动的实际主程序身份确认是 0.2.5/bc9b98a，42 项正常 UI 检查全部通过，6 秒成片压制 0.829 秒、完整解码通过、提醒调用一次，测试子进程全部自然退出。证据在 `tmp/workshop-playhead-20260923/daily-root` 和交付目录 `evidence/daily-root`。未修改用户工程或配置，未终止用户进程。以下旧日常版本描述为历史。

**2026-09-22 四条真实路径源码已验证，0.2.5 正在冻结构建；日常包此刻仍为下述0.2.4。** 新组装器将原A/B/C输入估算18290/18149/18161降至15475/15335/15346，未截用户需求/时长；原实现均未出站，此前构思已调用。只读复制原舰桥/锚链/深海说明后5次实调用，A/C真实预览成功、B技术失败保留；源码正常UI新任务两稿可预览，一稿已采用/播放/保存重开/导出（美术不足单列）。真实DeepSeek模型清单2项；当前Grok账号CLI含grok-4.7，保留选择4.6；未配置xAI API不冒称实测。封面已用截图所示透明母版的隔离副本跑通1秒冻结→选择器期间移4秒→主动更新→撤销/重开/PNG/PSD，母版哈希不变。SVG选框异常导致首播重载已修，源码短cue无该异常，HTML捕获仍约50ms/帧。CRT/木刻人工动作稿随包示例进入构建，模型新生成与人工稿分开记。见[完成计划](../../exec-plans/active/2026-09-22-real-generation-models-cover-motion.md)、[ADR0054](../../adr/0054-request-identity-and-frozen-cover-frame.md)。发布和最终EXE新生成验收尚在执行，不提前宣称交付。

**2026-09-22 封面字体修正已接入日常 0.2.4 / 2ba8ea4。** 直接使用根 `2ByteASR.exe`，转交 `dist/2ByteASR/2ByteASR.exe`。已按用户本轮明确授权提升日常包；本地编辑、等比缩放、完整模板保存一并进入日常入口。字体发现补齐应用/系统/当前用户字体目录及注册路径，当前本机123家族（此前110），37家族采用内置中文名称；新增目录项主要为图标字库，不冒称新增中文正文字体。可用中英文搜索，空查询不会写入“缺失字体”；文档仍存真实family/style，选用字体只在进程内载入。见[本地使用说明](../../integrations/LOCAL_COVER.md)、[完成计划](../../exec-plans/completed/2026-09-22-cover-fonts-daily.md)。

48项定向测试通过，源码/冻结包/实际日常包的字体文件身份、模板/PNG重开无界面检查通过，warm/plum离屏图本地查看。根启动器沙箱内测试未返回，关闭的仅是本轮创建的测试启动器；沙箱外同一根入口再次执行offscreen检查通过，实际子程序身份为0.2.4/2ba8ea4。未操作实际桌面，物理屏幕交互未代签。安装后Build Truth无差异、23份字体/模板资源一致；SourceSHA `3f9a022d6de86ddfcf65684b9530262655792e62791fa303964e42f114808ff0`，EXE SHA `7530d72eed724845ea1c7c867b6ae7c81a633c31a216033be2646e7a233d9aeb`。构建dirty仅既存.v2c/，之后为文档提交。原日常0.2.0完整保留于 `dist/before-local-cover-fonts-20260922-888d610/2ByteASR`，根启动器哈希未变；没有终止用户已有进程、改用户工程/配置或系统显示/网络/字体设置。交付记录在 `dist/cover-fonts-20260922`。以下候选/旧日常描述均为历史。

**2026-09-22 封面已按最新反馈收敛为本地编辑，交付独立候选 0.2.3 / 3fec45e。** 运行 `dist/local-cover-20260922/2ByteASR/2ByteASR.exe`；根日常入口仍为 0.2.0 / 888d610。Studio“制作封面”只有当前截图、新建封面、选择模板，取消 GIMP 选择页和本地编辑器的 GIMP 跳转。图片“等比缩放”统一控制八个手柄与宽高数值；取消可独立拉伸。新增“保存为模板”，自包含保存素材、文字、完整图层属性/顺序/位置，模板作为新文档副本打开，普通保存不会覆盖母版。选模板默认完整恢复构图；截图编辑器可显式换入此次截图。兼容原本地 PSD/.2bytecover，旧 XCF/模板/运行时保留而不迁移。见[本地使用说明](../../integrations/LOCAL_COVER.md)、[完成计划](../../exec-plans/completed/2026-09-22-local-cover-templates.md)、[ADR0053](../../adr/0053-local-only-cover-templates.md)。

本轮 **38 项定向检查通过**，warm/plum 编辑器与模板页离屏渲染本地查看；未操作实际桌面或启动 GIMP。候选静态 Build Truth 无差异，21 项相关资源核对一致，确认本地模板模块已编译且无完整 GIMP；日常启动器/EXE/metadata 前后哈希相同。SourceSHA `548706ebc52040c624c9bc54291dca2c2bcc9d8d7f320c5d0598388968ad1b4d`，EXE SHA `0bba2467d313f4c170578b4c6e928b47d4b4d86c8e146bef2c6e014c9a54ed75`。构建 dirty=true 仅既存 `.v2c/`；之后提交仅交付文档。**实际屏幕交互待用户简短检查，当前截图路由测试使用取帧替身，未新增真实解码/视频导出验收。** 以下可选 GIMP 描述为被本轮产品决定替代的历史，不再代表当前候选入口；旧系统遗留与 CLIP_MAPPING 状态未改。

**2026-09-22 可选 GIMP 接入已交付独立候选 0.2.2 / d904a71。** 路径 `dist/gimp-optional-20260922/2ByteASR/2ByteASR.exe`。制作封面先冻结帧并显示编辑方式；已配置/检测未选择/不可用三态明确，仅显式“使用 GIMP 编辑”启动。无 GIMP 可保存帧或本地简易编辑，不自动下载或进入 Photopea。主包不捆绑完整 GIMP，旧部署保留；专用工作区隐藏绘画工具、保留五项常用工具及图层/工具选项，完整工作区可记为下次启动偏好。宿主兼容现有深浅主题，XCF/模板/草稿/保存回执继续复用。详见[使用说明](../../integrations/GIMP_COVER.md)、[本轮计划](../../exec-plans/completed/2026-09-22-optional-gimp-cover.md)、[ADR0052](../../adr/0052-optional-gimp-cover-runtime.md)。

本轮 52 项针对性离屏/单元回归通过；warm/plum 宿主离屏布局本地查看，真实安装只读 PE 版本/官方配置检查。候选 Build Truth 无差异，15 项相关资源哈希匹配，确认无捆绑 GIMP；SourceSHA `ef6b3e720185348599fb56c8d95aa1ff362a749acbe76e44e5a28520c1e2fc63`，EXE SHA `3ba95c6b048fb46373e9fcad9be3bc80182407518cd3bcfc58e08dc5039dcfe8`。构建 dirty=true 仅既存 `.v2c/`。**本轮未启动真实 GIMP/候选图形入口，当前屏幕下实际交互待用户一次短流程检查**；旧 R7 原生结果仍属于旧包。日常入口仍 888d610 / 0.2.0，启动器/日常 EXE/metadata 哈希未变，未做生产提升。

R7 `CLIP_MAPPING` 只读核对原诊断/同步缓存为源尾点368784ms、解码时长367661ms，本轮未改视频导出代码、未复验。交接中的 DISPLAY2 临时125%（原100%）及 AppContainer/SID 权限遗留未核验现状、未恢复或清理。没有更改显示/系统网络/ACL、终止现有进程或外传截图。以下9月21日记录均为旧候选/日常包历史，不覆盖本条。

**2026-09-21 GIMP 本地封面已接通，可用候选 0.2.1 / bdb2560；用户要求停止后续测试并整理文档。** `dist/gimp-candidate-r7/2ByteASR/2ByteASR.exe` 是已运行的完整新包。默认使用受管理独立 GIMP 3.2.6 中文单窗口，冻结帧/中文可编辑文字/透明贴图、XCF 保存与模板、PNG/JPEG/PSD 导出、按文档草稿及原生另存联动已接入；不加载 Photopea，无在线转换，不重设原生窗口父级。旧库先备份，旧 PSD/私有工程/收藏/最近保留；Qt 轻量编辑入口继续兼容。见 [使用与交付说明](../../integrations/GIMP_COVER.md)、[收尾计划](../../exec-plans/completed/2026-09-21-cover-gimp-offline-workflow.md)、[ADR0051](../../adr/0051-local-gimp-cover-document-ownership.md)。

**日常入口仍为 888d610 / 0.2.0，尚未替换。** 自动审批阻止了候选提升（未通过的短片验收及用户最新停止测试指令），没有绕过。候选 SourceSHA `d2e9ff45027cbaf05f12f3aaa35088951c11b194ca7fe932af62f2428534c03c`，763 输入/752 原文件/404 编译模块/1 spec/4 主题资源一致；EXE 13,186,615B / SHA `537be5078237828159f9ff510ae5f23b88cbd2ad833834468b7c5c8ff508d2a8`。完整旧包在 `dist/before-cover-gimp-20260921-888d610/2ByteASR`；新 XCF/PNG/PSD 示例和证据在 `dist/cover-gimp-delivery-20260921`。

证据分版本：R6（92eca27）零网络能力 AppContainer 22 项通过；R7 26 项通过，含原生标题同步和返回 Studio 取帧/播放。R7 第 27 项短片导出预检失败：隔离测试工程源尾点超出媒体实际解码结尾（`CLIP_MAPPING`），没有把此失败写成已修复或编码通过。按用户要求停止重跑、150%/低倍率完整矩阵及未完成关闭/IME组合验收。XCF 实测保留中文文字、层组、独立贴图和所用效果；GIMP 导出的 PSD 文字/描边/阴影栅格化，Photoshop27.4 实测文字层0，独立人物往返移动24×12通过。原生另存由用户协助，已匹配回执并重开验证。**测试左侧显示器仍为临时125%（原100%）**：用户 Escape 停止桌面操作后未再自动还原。外部 agy 图审被拒，使用本地看图。下文 Photopea 条目为原日常包记录，不是 GIMP 验收结论。

**2026-09-21 封面 Photopea/PSD/模板已交付日常 EXE 888d610。** 默认封面入口内嵌官方在线 Photopea，宿主提供冻结帧、模板、PSD保存/图片导出；Qt回退保留旧`.2bytecover`，新底图解锁、八柄10/20DIP视觉/命中、角点等比/边柄单轴、紧凑图层/属性与独立撤销。PSD保留独立图片与可编辑中文文字，模板以自包含PSD/缩略图/稳定层ID槽位管理，母版版本与8秒空闲草稿分开，重启可恢复。官方品牌/广告保留，不冒称离线或自托管。

最终同一EXE三DPI分别216/212/212项，独立新进程恢复9项，日常根启动器实际子进程再9项；原PNG改名、临时冻结帧清理后模板仍可用。含原生Photopea边角变换/中文输入/多图拖入、PSD往返、模板更新/取消/复制/改名/删除、错文档/伪done/重复保存拒绝、不可写重试与profile阻断网络回退。返回Studio保留工程/播放头/历史，并完成取帧、播放及单次2.5秒I/O成片全解码。38相关单测按文件通过，未重跑ASR/生图。13项真实注册表值/3份既存配置文件前后相同。此前主题、单轨、剪切映射、I/O、取帧及编码实现保持。

交付SourceSHA `f2d16da7…bc406a9`，747输入/736原文件/398编译模块/1spec/4主题资源Build Truth零差异；EXE13,169,386字节/SHA `ce517c6a…81a56b`。根启动器未改，完整旧e555197在`dist/before-cover-photopea-20260921-e555197/2ByteASR`（16,406文件/1,769,061,917字节核对一致）。两份模板PSD、PNG示例、三DPI截图/操作回执/指南在`dist/cover-photopea-delivery-20260921`。本机点击封面至可编辑7.546s，Photopea首次加载2.833s，PSD回传1.134–1.339s、落盘0.017–0.018s；取样已开多份PSD时主进程970.3MiB+WebEngine569.4MiB，不承诺单文档稳态或全网络性能。

**实际边界**：Photopea需要联网，Qt不无损导入外部高级PSD；近期草稿不保证每键即时落盘，多窗口共用最近草稿。最终PSD在Photopea及本机Photoshop27.4实际改中文/独立人物平移24×12px/另存重开通过；Photoshop缺思源Heavy导致改字时字体替代，未通过字体外观保真，交付附字体/OFL许可证且未自动安装。GUI证据为实际窗口的Qt输入事件与截图，不代签人工审美；agy外传被自动审批拒绝，使用本地读图。见[完成计划](../../exec-plans/completed/2026-09-21-cover-photopea-psd-templates.md)。

**2026-09-21 主题事件与稳定木刻已交付日常 e555197；模型整稿与预览起播交接仍有边界。** 保留认可CRT v3/木刻v5独立基线与封面功能。人工精修CRT以整机分区捕获、屏内短促失锁恢复、真实时间扫描、线收点余辉/外壳遮罩退出；木刻明确木纹宽窄疏密/侧年轮/厚边和静态阴刻，双板扣合、刻槽显露、印记一次回应、补偿旋转轴后收齐退出。15条连续消融定位ink-sheen为主要扫白干扰、press-light叠加，单冻main纹理没有可测贡献；去亮带仍保留wood-press。最终木刻三时长源图阅读字区恒定，编码后笔画范围均值0.012/0.020/0.031，实际EXE短片0.063；不作审美评分。

guidance 20260921.3进入生成/六段/定向修订/保护/图审；定向修订补技能与现有MotionSpec校验，不再强制旧无限CSS合同。向后兼容breathe durationMs只走真实时间前缀，旧稿时序不变，详见ADR0049。114回归、28真实调度样本、两主题23/23运行门、10换句字体检查、最终根EXE各23项采用/完整播放/保存重开/1.5s木刻与6s CRT导出完成。727输入/716原文件/391模块/1spec/4资源Build Truth零差异，SourceSHA b84289f0…5d2fc73，EXE SHA ce06107c…310c513；10注册表值/3配置文件本轮前后相同，旧437977d完整回退在dist/before-theme-event-20260921-437977d。

**明确限制**：获授权DeepSeek V4 Pro两次completion均length截断（正文0及3972字符），保留原稿，未第三次/未换模型，人工精修不冒充模型成功。首次可见PNG CRT142.5→149.8ms、木刻150.5→154.1ms，持续请求较稳但不等于FPS或消除冷成本；同包木刻旧/新实际起播均有暂停帧到新时钟交接约0.2–0.35s，短cue首次表现未彻底解决。用户点名三个附件缺失，使用已核验本地原件，没有代认用户9分。完整两版三时长全幅/字区与真实成片见dist/ai-theme-event-delivery-20260921/index.html及README；[完成记录与开放边界](../../exec-plans/completed/2026-09-21-theme-event-motion-and-stable-wood.md)。

**2026-09-21 本地封面编辑已正式交付日常 EXE 437977d**：Studio新增“制作封面”，点击冻结工程/时间并复用高清取帧；独立Qt图层画布支持本地图/透明PNG、拖动缩放/多选/锁定/排序、中文多行与真实字重/描边/阴影、独立撤销、自包含`.2bytecover`原子保存和原像素PNG/JPEG。保存帧入口保留，封面/图片/帧/视频目录独立，返回Studio不重置项目/字幕/位置/历史。MODEL_STARTED改为真实worker启动事件；新测试继承隔离覆盖显式QSettings、spawn、实际EXE与根入口，本轮9相关注册表键值和3份现存配置前后无变化，不追认历史。

**最终证据**：同一冻结EXE 100%完整46门（120.580秒/70次11层循环，全流程143.898秒），125%/150%各42门，提升后根启动器实际子进程再42门。2倍速工程8.25秒→源12秒，切点前后4.49/4.51→源4.49/4.52正确；同进程含字幕帧和2.5秒1440p60视频导出/全解码通过。首次取帧0.802秒、底图准备0.828秒（未含窗口构造），保存/重开后台任务0.035/0.028秒，PNG/JPEG0.174/0.118秒，拖动20事件P95 15.3ms；稳定循环约649–660MiB。真实4小时3835字幕副本最终包前后8次seek/起播、4次深处封面与状态保护通过，61.584秒，结束静置515MiB（之前483MiB）；一小时取帧约2.1–2.3秒、三小时6.3秒。较冷源码轮三小时76.3秒且起播曾超10秒，未冒称已修复冷FLV准备问题/全部长时硬件稳定。

**交付与边界**：SourceSHA `7bed9547…d3dbf52`，727输入/716原文件/391嵌入模块/1spec/4主题资源Build Truth零差异，EXE13,108,256字节/SHA`11eead2d…107e0b`。根启动器未改，完整旧fb88d10在`dist/before-cover-437977d-fb88d10/2ByteASR`；示例可编辑工程、2560×1440 PNG/JPEG、三DPI界面和证据见`dist/cover-delivery-20260921/README.md`。木刻/CRT完整动画alpha测量与五时刻完整装饰取帧已验证，未测量/失效HTML明确回退；任意第三方脚本、真人声音身份/唇音听验、用户审美仍不代签。本轮无ASR/云校对/生图调用。[完成计划](../../exec-plans/completed/2026-09-21-local-cover-editor.md)。

**2026-09-21 字面材质与完整动效精修已交付日常 fb88d10**：CRT确认无主体入场、退出仅45ms的旧缺陷，现完整机身→通电→显字/熄字→暗屏→整体退场；磷光栅格与前置玻璃作用到字面。木刻在双板/人物印上收紧留白，阴刻暗边/亮唇与木纹、局部低频受光可辨；最终CRT v3/木刻v5均为明确人工精修，未增加模型生成调用。生成/六段说明/修订/图审guidance 20260921.2，修复图审漏发exit，新增6秒/1.5秒真实首尾与持续取样；旧稿/当前稿/精修稿12条完整30fps游戏对照及原件交付于dist/ai-material-delivery-20260921。33代码回归、42最终动效门、10换句检查、最终根EXE两主题各23项采用/播放/保存重开/成片均通过。715输入/382嵌入模块核验零差异，SourceSHA c36f065f…187c8；完整99e4810回退保留，用户工程/配置不改。常态逐帧响应持平，木刻冷首次PNG仍多约81ms；木刻仍为风格化工艺，用户审美未确认、模型首稿稳定性未新增实测，均明确在报告披露。[完成计划](../../exec-plans/completed/2026-09-21-caption-material-and-complete-motion.md)。

**2026-09-21 主题框体与自然动效恢复已交付日常99e4810；模型首稿美术稳定性仍开放。** 最新要求是保留实质主题框、可辨角色和认可动效，去框/开放字组/全静止阅读不再是默认改良。小熊长框恢复15条原动作、CRT恢复9条，原大雪镜熊22条中仅镜片往返缩幅降重复以消除1.5s快速明暗跳变；各自增加冰切面/接触/玻璃/机壳层次。实际生成、六段说明、技能、增强/整稿改版、审核/修复路径均已纠正；用户锁与原稿可追溯。

最终包SourceSHA `beb0e296…1f958e`，714输入/703原文件/381模块/1spec/4资源核验零差异；EXE13,042,206B/SHA `e80e2ca9…60dae7f`，根启动器不变。回退`dist/before-framed-theme-20260921-ceb71a4`、`dist/before-framed-reopen-20260921-9c991c5`。最终根入口纸牌/CRT/大熊各23项真实预览采用/完整播放/保存重开/6秒导出通过，设置SHA不变；用户工程与字幕内容/时间未改。修复真实重开load-at恢复位置后时钟又归零导致字幕准备30s超时，未放宽就绪门；26项相关播放回归通过。

四主题同游戏/同文/同画幅6s与1.5s三方连续动画、同尺度细节、自包含主题与来源在`dist/ai-framed-delivery-20260921`。模型新纸牌生产者9c991c5，三稿保留实体框但分别因大留白/套印错位/长句裁切拒绝，0/3可交付；B后人工修订明确单列，不能认领模型首稿成功。最终99e4810只追加重开修复与诊断，未另生成一轮。大熊雪沿全幅可辨度、CRT Balatro专属性、纸牌印章精细度仍有限，真人审美未代认。详见[活动计划与证据](../../exec-plans/active/2026-09-21-framed-theme-motion-restoration.md)。

**历史记录（本轮用户已否定去框与减动方向，不再沿用其“部分达成”评价）：2026-09-21 旧交付 ceb71a4**：停止自动继承历史单作“无字装置/实体CRT”指令；真实字幕驱动六段设计说明，data-emphasis按内容匹配字组；美术整稿改版允许排字/材质/布局/动作协同变化，技术补丁与显式锁/手工差异保留；先真实关键帧后完整动画，移除旧审核评分门。三件旧作与CRT/熊三版模型作品完整动画、同游戏同正文同尺度对照留证，新木刻首次三稿仍有底板，后续模型改版移除整板并修正540p折行。CRT扫描、木刻套色进入文字，熊减少闭合框和光晕；Balatro辨识、熊角色接触与主题美术仍弱，不认领稳定满意。

最终包SourceSHA `e4add02a…80127e`，713输入/702原文件/380模块/1spec/4资源Build Truth零差异，EXE13,036,174B/SHA `ff5ffea7…14504`；根启动器未改，回退`dist/before-ai-art-20260921-a59d5e6`及中间`before-ai-art-final-20260921-0c77a4c`。101项组合与最后24项定向回归通过；实际CRT21/21、木刻21/21，熊20/22（两帧严格像素MAE超2，未降阈值）。根入口最终全新DeepSeek V4 Pro生成→完整预览→采用→播放→保存通过875.765s；首个重开有准备遮罩/旧审计in_ms赋值错误，另次同EXE重开播放后33.047s实际压制9s/270帧，完成页与原生播放/全帧检查正确，旧审计随后无音轨音频属性报错，总结果false保留。不是无异常单次E2E；真人与严格门未关闭。作品/档案/动画/实际导出在`dist/ai-typography-delivery-20260921`，详见[完成计划](../../exec-plans/active/2026-09-20-ai-typography-art-direction.md)。

**2026-09-20II · 首媒体黑屏/初始位置/识别方案记忆/HEX 输入四修已交付日常 EXE a59d5e6**：①新工程拖入偶发黑屏根因=**加载期换绑风暴**（用户 studio-open.log 实录：原始 FLV loadfile 未完成→代理缓存命中立即 replace 成 optimized.mpv→13.4s 后 continuous.mkv 再 replace，三次加载全被打断，observed_media_ms 恒 0、18s+ 无 MPV_FIRST_FRAME）——修=`_activate_multitrack_preview` 换绑风暴门（MEDIA_OPENING+_startup_play_requested+不同源→登记 VIDEO_REBIND_DEFERRED，画布 READY 转换 singleShot 补切；gap/EOF 恢复链不受门影响）。②首媒体 8.589s 起点根因=dropEvent 把落点 x 换算成插入位置（未命名工程17实录 REBIND project_ms=4457）+时间轴跨工程 playhead 残留（set_project 从不清零）——修=空工程（media_pool/video_tracks 双空）首媒体强制 position 0+`video.load(path,"",start_seconds=0.0)` 原子 load-at-0+set_project 身份变化时 playhead/visible_start 归零（已存工程 35s 恢复顺序不变）+结构化日志 MEDIA_FIRST_LOAD/PLAYER_INITIAL_SEEK。③识别方案总回 Qwen 根因=进 Studio 打开工程回灌工程方案占据 combo 且新建/另存/更新不落 last_selected——修=创建/另存/更新/开始运行四点固化 last_selected+`_return_to_settings` 轻量恢复全局方案（`_apply_profile_controls` 只同步控件不动工程绑定）；优先级定案=工程明确方案（进该工程时）>全局上次使用（主页/返回/启动）>有效默认。④HEX 输入被打断根因=**焦点看门狗每 2s 在模态对话框打开时抢焦点**（`_editing_has_focus` 的 `isAncestorOf` 不认对话框内输入框→对话框失焦→editingFinished 以中间态触发→回写上一合法值）——修=activeModalWindow 非空直接 return+任意应用窗口可编辑控件视为编辑中+ColorPicker 编辑/提交分离（完整合法即时预览、`_sync_fields` 等值兼容检查不重写、非法提交恢复+红框轻提示、blockSignals 防递归）。验证：15 项新回归全绿；headed 10×新工程 MP4 与 FLV（代理路径）各 10/10 零黑屏全 0 起点；方案 B 选择→工程占据→返回主页→重启全链保持；真窗口 HEX 手敲跨 5s 看门狗零抢焦点；EXE=a59d5e6（SourceSHA 6c61d70b，713 输入，frozen 冒烟 ok）。已知无关失败（HEAD 既有）：p62 双波形/playback_lifecycle×2/p213 style_scope（并行轮域）。详见[完成计划](../../exec-plans/completed/2026-09-20-first-media-black-playhead-plan-hex.md)。



**2026-09-20 · 运行日志横滚/MOSS 乱码/DeepSeek vision-exp 复活三修已交付日常 EXE 7a6cd1a**：①完成页「本次完整运行日志」横向恒最左——`QTextEdit.append()` 把光标停在长行末尾，任何后续 ensureCursorVisible（页面显示/详情行展开/resize）都会把横向滚动条拖到最右；修=统一 helper `append_log_html_keep_left`/`set_log_html_keep_left`（光标停回行首 + 钉 h=minimum + 纵向追尾），追加/整份重载/模型工坊下载日志全路径接入，手动横滚保留。②MOSS 中文乱码——worker 以 `python -I` 启动，**-I 隐含 -E 无视全部 PYTHON* 环境变量**，ACP=936 机器管道子进程 stdout 落 GBK、父进程按 UTF-8 解码 → 中文全 U+FFFD（ASCII 幸存，与截图一致）；修=`python_utf8_command()` 在解释器后插 `-X utf8`（显式选项穿透 -I）+ `utf8_worker_environment()`，覆盖 MOSS 双路/FireRedLLM 争议/FireRedVAD/ECAPA/探针 7 个 spawn 点。③vision-exp 复活三环链——识别方案快照 `llm_config_ref` 存旧值 → 启动 `_apply_project_profile` 回灌编辑器（`_applying_profile` 连脏标都不亮）→ 运行前 `_save_ai_configuration(require_ready=True)` 把污染值持久化并真实拨号；修=墓碑 `RETIRED_MODEL_IDS` 三层拦截（resolved/catalog/validate + 方案回灌跳过）+ 从 deepseek 目录移除 + **保存 AI 配置时同步方案书签** + 编辑器「已不可用」显式警告。结构化留痕 `AI_CONFIG_SAVED`/`AI_REQUEST`（无密钥）。验证：21 项新回归 + 相邻 200+ 项全绿（offscreen）；真实 `.venv-moss` + 真实 `_run_streaming_worker` 中文/日文/emoji/中文路径零乱码（反事实：旧姿势纯中文行必乱码）；用户真实 profiles.json 副本启动不再复活且给出提示；DeepSeek 真实请求拨号 deepseek-v4-pro；headed 真屏 h=0 截图留证；`--runtime-fixes-audit` 源码+frozen 双跑 ok=true。EXE=dist/2ByteASR（git 7a6cd1a=最终 HEAD，SourceSHA 6b6b1b0e…abc67，2026-09-20T14:56Z；Dirty=true 来自未跟踪 .v2c/）。未做：GPU 模型级整段 E2E（对三修无增量覆盖）与真人验收。详见[完成计划](../../exec-plans/completed/2026-09-20-log-scroll-moss-utf8-deepseek-persist.md)。

**2026-09-20 · 默认单轨、切割保字幕、范围与保存帧已交付日常 EXE 4c107c5**：修复右侧切割后代丢字幕、共享工程 I/O、冻结高级样式/队列依赖和失效预览 ASS 检查。非 MOSS 默认统一轨，不隐式分离；原标签留证，去重原始发言 >10 才自动主要候选，其余一个背景组，人工覆盖优先；批量整理/两种删除可撤销。稳定重叠布局及后台全分辨率 PNG/JPEG 保存帧已接入。源连续51项、最终冻结连续51项、日常启动器重启3项均通过。获准的一次真实12秒阿里ASR在最终EXE生成4条/1轨，进程证据仅FireRedVAD和API worker、无MOSS/ECAPA；同进程继续归类撤销/切割/两次高级范围导出/保存帧6项通过。此前上传前的analysis预检误要求校对密钥已修复，未多发一次音频。

交付：SourceSHA `f9bfa234…73752b8e`，707输入/696原文件/377嵌入模块/1spec/4资源Build Truth零差异；EXE13,013,823字节/SHA `110eeaba…84834b8`。根启动器未改，旧935b15a整包在 `dist/before-single-track-4c107c5/2ByteASR`。最终2.5秒重叠高级导出5.773/5.579秒，真实ASR链20.011秒（文件处理10.382秒/API worker2.307秒），含字幕帧0.703秒；均是本次墙钟而非严格benchmark。相关分组回归43+29+15+14项通过，未跑全仓库。该阶段封面未实施；2026-09-21本地Qt编辑器已正式交付，见本文顶部。任意HTML外伸装饰避让与人工听辨/长时稳定性仍未覆盖；早期测试存在偏好隔离缺口，不能保证所有窗口/导出偏好全程未变，详见[完成计划](../../exec-plans/completed/2026-09-20-single-track-cut-range-frame.md)。

**2026-09-20 · AI字幕设计935b15a已交付日常入口，主题质量仍有缺口**：最终生产935b15a，SourceSHA 8248e726…574f35a，EXE 12,973,598字节/SHA e919d107…72f31e80；698输入/687原文件/370嵌入模块/1spec/4资源Build Truth零差异，安装后哈希及两个实际进程内身份一致。根2ByteASR.exe未改，原86ada35完整保存在dist/before-ai-design-20260920-86ada35，中间d83265c亦保留。原截图的重复主题/关键词误拒、内嵌SVG误判、矛盾状态均由原件重放确认并修正；现按方向→独立源码→有界修复→真实动画→落盘/继续推进，失败不抹去成功稿。

**真实结果**：同需求DeepSeek/v4-pro三轮技术动画0/3、3/3、初次2/3→C单字段修复后3/3；首预览无/626.844/374.328秒，初次总119.907/1105.922/767.406秒。第三轮另有61秒取消和原UI逐图审查期间DISMISSED导致选择失败，全部保留。Gemini/agy雪镜北极熊3/3、零内容修复，CLI终态解析恢复后累计处理635.172秒。纸牌/金币构图未稳定达标，CRT也仍有主体占比大、Balatro关联弱的问题，技术成功不记审美通过。

**最终冻结证据**：935b15a从根入口恢复第三轮保存稿，45+7项实际按钮/动画/采用/保存/新进程重开/6秒1080p导出检查全部通过，总233.204秒、导出31.687秒，新增模型调用0、稳定设置哈希未变。第三轮完整生成生产者是d83265c；不宣称最终935b15a重新从空需求生成三稿成功。源码23门动作/生产帧对照及d832真实2×/4×北极熊GPU录屏另有证据，无严格旧性能基线。未做最终EXE物理断网，未做真人验收。精选档案和实际成片在dist/ai-design-delivery-20260920；[完整结果、参考映射与剩余验收](../../exec-plans/active/2026-09-20-ai-design-reliable-delivery.md)保留active，未强行勾全通过。以下为历史快照。

**2026-09-20 — 渐变、字幕首帧、字词切分与阴影圆盘已进入日常包**：生产 **86ada35**，SourceSHA **80e7a35a…445957dc**，EXE **12,953,984 bytes / SHA256 dbff9614…187ead1**；692输入/681原文件/366嵌入模块/1spec/4资源 Build Truth 零差异。根 `2ByteASR.exe` 实际子进程PID43916、路径dist/2ByteASR、工作目录与包内身份一致，26项正常入口交互通过、退出0；git_dirty=true仅既有`.v2c/`。旧a64db1e包完整保存在`dist-prev-a64db1e-before-gradient-20260920`；四份原工程SHA不变，全部验收使用隔离项目与配置。

**根因与实际验证**：旧primary_color覆盖丰富fill、Qt梯度轴长度错误；现在停靠点/角度/alpha贯穿实际字面与成片。静态字幕共用Qt字形墨迹锚点，避免LIVE/Fidelity行框接管移位；字幕时钟改取真实观测帧，消除解码停顿时预测到下一句又回到上句。最终EXE冷/热/两行/新字体/视口变化及100/125/150%DPI均有连续GPU录屏；100%五组512匹配帧位移0px。自动字词切分用右词start并精确匹配当前文本，手动剃刀保留切点、整token分配，文字编辑不改时间；真实73410ms鼠标切分、撤销重做、保存重开和4秒成片，右段首帧73416.667ms（60fps额外+6.667ms）。圆盘四方向、单次拖动撤销、38逻辑px输入框对齐与三档DPI通过。

**回归与成本**：最终日常包17项异常隔离/阴影及14项普通导出门全部为真，12秒同62cue工程普通 **8.624s**、渐变 **9.950s**（另一次配对7.577/10.191s，单轮负载有波动）。本轮唯一六分钟62cue渐变导出 **210.216s**，相对173.107s旧普通字幕记录+21.44%，画面不同且不能称性能持平。六分钟生产者为25730f9；随后仅补进度UI权重，最终包9个编码/时间映射模块的编译代码与该生产者相同，并以实际短片重验进度从5%进入编码；没有再跑一次全片。静态PNG按需绘制复用并接既有FFmpeg图，不新增全片Python媒体中间合成。

**保留边界**：取证复现约7屏幕px切换，未复现用户所述约50px幅度；首字音素准确性没有人工听辨（保留原音/频谱/ASR证据，不将+6.667ms渲染误差当ASR精度）。原工程5.642s两条同作者位置字幕仍叠印，本轮未重排布局。作者动画/HTML/词高亮继续原后端；未重跑全片MOSS、未新增模型请求。冻结assert被optimize移除、旧审计退出/抓图/取样缺陷均已纠正并保留失败轮次；只认最终显式门结果，不宣称全仓全绿或真人操作验收。[本轮完成记录与证据索引](../../exec-plans/completed/2026-09-20-gradient-first-frame-word-split.md)。以下为历史快照。

**2026-09-20 — 字幕稳定性/快速分轨/阴影/压制页已交付日常入口**：EXE代码 **a64db1e**（前序e7bbf80/6d1fb2c），SourceSHA **c1938422…0eba55c0**，688输入/677原文件/363嵌入模块/1spec/4资源Build Truth零差异；根 `2ByteASR.exe` 实际子进程与身份通过。git_dirty=true仅保留起点未跟踪`.v2c/`；原用户工程/配置未改，完整be121ff旧包在`dist-prev-be121ff-before-caption-20260920`。当前默认分轨为原生标签优先，否则VAD+ECAPA，不再默认完整MOSS；显式Filetrans使用精确`qwen-audio-3.0-asr-flash-filetrans`，真实请求不追加MOSS。证据不足的短身份默认归档，可手动并入/恢复，API人工文字/时间、undo/redo、重开及分轨导出有证据。

**本轮证实根因与验收**：source字幕DTO被重复投影到timeline造成cue ID找不到，局部异常污染字幕全局所有权；单cue基础回退保留作者主题，共享合成错误有界恢复。另样式/文字事务未刷新detached timeline view，视频路由保留旧style_id；旧阴影重复叠加半透明环造成非线性。现已刷新投影、阴影mask只乘一次alpha。最终EXE单cue/共享故障、seek、切工程、导出返回、0/25/50/100原生像素、100/125/150%DPI以及可调双栏真实处理帧通过。H264阴影25%/50%实测比例0.2532/0.5029，文字/描边独立。

**实测与限制**：同一45.199s多人任务音频，普通Flash总50.197s，Flash+ECAPA总54.761s（声学3.382s），Filetrans总26.740s；旧Flash+完整MOSS89.193s为先前同音频记录，网络/负载非同时受控。ECAPA匿名身份待听辨；普通Flash漏尾已标degraded_success，不臆造文字。最终EXE同一368.883333s/1440p60/CRF20 medium全导出 **173.107s**，比155.495s基线慢 **11.326%**，主要差异在FFmpeg编码157.388s vs140.082s；未退回重型合成，MP4 **SHA256逐字节相同**。不能宣称性能完全持平；人工身份/真人唇音仍 **NOT VERIFIED**，4个已证实基线同样失败的旧测试期望未据此宣称全仓全绿。[本轮交付/失败记录/证据](../../exec-plans/completed/2026-09-20-caption-stability-fast-speakers.md)。下方为先前状态快照。

**2026-09-20 · 成片同步/导出修复已进入日常包，最终 EXE 完整导出通过**：生产 **be121ff**，dirty=false，SourceSHA **83e3dd89…1fe8bc9c**，构建2026-09-20T04:23:11Z；683输入/672原文件/361编译模块/1spec/4资源 Build Truth 零差异，根目录 `2ByteASR.exe` 实际启动身份一致。相同真实368.883333秒工程、普通字幕123条、H264/2560×1440/60fps/libx264 CRF20 medium，从点击到成片可用 **1066.172→155.495秒**（2分35.5秒，2.372×实时，减少85.416%）；准备0.587秒、解码/字幕/编码与音频140.082秒、校验发布14.826秒，最终617.65MB/13.395Mb/s。旧导出误用源域预览ASS；新导出捕获公共工程域字幕快照，实际开中尾同句像素出现误差 **−1183ms→0–0.33ms**、消失一帧内，音频三窗口偏移0ms；画面差异0或1帧，无累积漂移。候选63aca08首GOP定格被发现并拒绝，已修正FLV seek/trim后重建，本段数值全部来自最终包。最终成片开中尾实际原生有声回放、确定进度/732处理预览点/有效封面、包内重启与日常入口重启偏好通过；实际编码取消0.188秒且无半成品/自有进程残留。真实Flash使用当前阿里端点，缺speaker时同45.199秒冻结WAV进入MOSS；最终22条/4模型标签、12未判定，源Studio重开5泳道及20个显式分轨文件一致，默认无SRT/TXT；尾请求ASR_RESPONSE_HAVE_NO_WORDS保留降级提示。占位后缀精确迁移、可选前后缀与确认后偏好恢复已验证。旧包保留 `dist/before-export-sync-20260920/2ByteASR`，原工程/媒体/用户配置未写入。

**仍开放**：人工说话人身份准确率、真人观看/唇音验收；复杂重叠轨仍走原合成，长FLV非零范围为正确性可能额外解码；历史KI-36与稳定60Hz门未解除。本轮活动计划保留人工门：[验收表、证据路径及候选失败记录](../../exec-plans/active/2026-09-20-export-sync-performance-speakers.md)。下方为历史状态。

**2026-09-20 · 时间轴识别/说话人/完成页修复已进入日常包，人工与严格性能门仍开放**：`dist/2ByteASR/2ByteASR.exe` 生产 **7ae24c0**（dirty=false，SourceSHA **86808bfe…02a2ae**），674 输入、663 原文件/355 编译模块/1 spec/4 资源 Build Truth 零差异；根目录 `2ByteASR.exe` 实际启动后的进程路径/提交/指纹一致。最终包 100/125/150% 各中英日、实际拖放/撤销重做、1/2/4×跟随、双视频轨、切点及独立结果导出通过；170 秒重排/重复/2倍片段/空白续播另通过。四次 GUI 各导出12文件，48文件文字、数量、说话人及时间逐条复核通过（SRT/JSON 毫秒精度，ASS 厘秒，TXT 原文）。源码真实模型流程：1801.334 秒录播的 02:00–03:00、10:00–11:00、20:00–21:00 → 180.000 秒 / 2880000 samples，最终91条；另170秒组合 /2720000 samples，最终86条；均为独立工程。MAI整段1请求7.532秒，10秒切块18请求串行182.93秒（36请求作用域标签不是36人）；普通Flash无speaker，Filetrans真实diarization 8.3秒、54行/4标签。默认隐式SRT/TXT移除、旧文件保留，原工程/用户配置未写入。13文件139项自动化测试通过。**限制**：冻结UI读取源码真实QueueResult，不冒充EXE内再次识别；无人工参考，91条中23条未判定，不报告准确率改善；稳态单轨绘制中位16.1–18.5ms，双轨21.1–27.0ms，冷段最大绘制间隔1.58秒，未达全场景稳定60Hz，未做本轮WASAPI唇音同步。旧包保留于 `dist/before-timeline-20260920/2ByteASR`。详见 [本轮计划](../../exec-plans/active/2026-09-19-timeline-recognition-speakers-delivery.md)、[已知未完项](../../KNOWN_ISSUES.md) 和 [ADR0043](../../adr/0043-timeline-recognition-snapshot.md)。下方为历史交付状态。

**2026-09-19 II · 识别方案独立化 + 进工程提速 + 设置即开 + i18n 冻结启动修复（方案A/B全回归，staging=08f403b 待换入）**：用户四问题闭环（plan：exec-plans/active/2026-09-19-profiles-entry-settings-i18n.md）——①**P0 方案串改根治**：根因=ProjectProfile 只是引用薄壳（仅 3 个后端枚举 key），全部 ASR 细参数（provider/protocol/model/url/转写风格）住在全局唯一 `RUNTIME_SETTINGS["models"]` 单槽——改任何方案都是改同一个槽，切方案也不回填（llm_enabled/llm_config_ref 为死字段）。修=`ProjectProfile.asr_config` 深拷贝快照（v2 schema，v1 首读一次性备份 profiles.v1.json）+`_apply_profile_asr_config` 切方案全量回填（UI+全局+密钥占位符，密钥仍走 DPAPI 按 provider+base 引用）+隐式保存（保存按钮/工坊/API预设/识别启动/Studio回写）只同步**激活**方案快照+脏态切换三选提示（保存并切换/放弃/取消，按钮身份用角色判定不比文案）+llm 开关/断句模型恢复+切"自定义"清 last_selected+PROFILE_RUN 脱敏留痕（api_host 只留 netloc）。验证：新测试 11 项（store 独立/深拷贝防共享/v1迁移备份/另存改名删/UI apply往返/saveB不动A/切回A原值/三选流/无脏不弹/自定义解绑）+headed 全回归 27/27（含**重启第二进程** A/B 差异持久化：嵌套参数 api_transcribe_style clean/verbatim 保留）+执行层验证到 `RUNTIME_SETTINGS["models"]`（service.run_media_queue 唯一读取源）；**真实 API 识别未跑**（需用户密钥+计费，dev 无权代跑），到持久化边界为止。**存量方案说明**：Mai/Qwen api 的历史 API 参数本就只有全局一份（未存过 per-方案 值），不可恢复；两方案首次保存后各自落快照。②**P1 应用设置即开**：动画仅 180ms 非主因；真凶=`load_build_identity()` ×2 无缓存（源码模式 git status --untracked-files=all + 全源码 SHA256 ≈300ms/次）+全窗重建。修=默认调用进程内缓存（显式参数调用不缓存，invalidate_build_identity_cache 供打包脚本）+设置窗 ENTRY_ANIMATED=False（其余弹窗动画不动）。实测 dev 1000ms→**稳态 110-140ms**、无入场动画、opacity 即时 1.0。③**P1 进工程**：真机日志定位=READY_GATE 1.65s 后主线程 3.7s 空窗（PLAYBACK_HEALTH 心跳缺失）+恢复播放头 seek 4.9s 才落地+音频 6.4s；本地复现（真实工程副本 6.4GB FLV+18GB continuous proxy 缓存）=冷开 3.9s（hydration 分相：layout_restore 705ms/timeline_window 306ms/cue_selection 137ms+QC 分片 539ms）。修=hydration 重阶段切块 yield（恢复界面布局/恢复播放位置，最大单块停顿 1100→720ms，进度动画不再僵死）+阶段文案带已用秒（等待播放器期间持续跳动）+打开路径重 import 空闲预导入（begin() 首停顿 543→191ms）+MEDIA_RESTORE_SEEK/post_open_multitrack_sync/post_open_reload_edit_playback 三处插桩（用户机门后 3.7s 空窗下次会话日志可直接归因）。进程内重进=0ms（既有热路径短路）。**目标达成口径**：用户机门本就 1.65s（≤2s ✓）、进程内重进 0ms（≤1s ✓）；用户机门后 3.7s 因不可本地复现（F:盘/会话依赖），以插桩交付归因证据而非盲修。④**P2 i18n**：en 缺口 836→228（≈218 条数据值：模型分/文件名/计数，非界面文案）+ja 旧表 496 条英文兜底补真日文；动态模板批改（AI 摘要"已配置 · 未验证"/ASR·AI 保存状态六态/方案提示/就绪门阶段/CTA 三语/角色卡状态短标签——_status 保持中文 token 防比较失效，消费点 translate）；管理术语库按钮 130→175px 防 EN 截断；**冻结启动丢语言修复**（用户问题④核心残留：源码正常、冻结启动恒 zh——import 链早期把"设置就绪前"默认值读进 i18n 缓存；修=`_apply_ui_language` 先 invalidate_language_cache 重读+下拉选中态同步+STARTUP_LANGUAGE 留痕；**staging EXE 隔离验证标题=スマート字幕ワークベンチ**）。en/ja 键对齐+占位符校验 6 测试；GUI 三语言截图视觉复核两轮（已关闭→Off/截断修复；CDN 同路径旧帧误判坑用程序化探针双证据规避）。⑤**测试与构建**：宽回归触及面全绿（profile/i18n/settings/progressive/controller 60+）；test_ui_polish_round 2 失败为**基线存量**（worktree 对照 6de1dae 同样失败：术语库改版后 search-collapsed 预期过期+api-key-missing 徽章）；测试污染攻防：dev settings 根=仓库根+控件销毁期存在尽力保存者（HEAD 历史测试值同源），方案测试用会话级 stable_settings_root 重定向钉死 tmp。EXE：-Clean 重建 25255aa（Build Truth 663 输入零差）→发现冻结语言 bug→staging 重建 08f403b（含修复，隔离验证 PASS）；旧包备份 dist-prev-8c0a300-prebuild；staged 换入完成：**最终 dist=dee825a**（含方案语言回灌修复：历史方案 language 字段在启动 3 秒后把用户语言覆盖回 zh 的第二层根因，STARTUP_LANGUAGE en→zh 真机实录；字段保留存储永不应用）——Build Truth source SHA 零差、**实机启动（用户 en 设置）标题=Smart Subtitle Workbench 且持续 6s+ 不回翻**、隔离 ja 启动=スマート字幕ワークベンチ 持续。中间包备份 dist-prev-25255aa-langbug/dist-prev-08f403b-partial。冻结冒烟 5/5（12min FLV 工程）。**待办**：staging 换入 dist+最终 EXE 四流程复核；用户真机验收（方案切换体感/设置即开/EN-JA 启动语言/进工程插桩日志回收）。

**2026-09-19 · P0 生成剪辑丢字幕终局（非破坏式投影）+ 右侧控制区整合 + 候选解释真实化（8c0a300，EXE 已重建入位）**：用户三项闭环（素材＝VIII 同工程；plan：exec-plans/active/2026-09-19-clip-subtitle-loss-unified-strip-candidate-explanations.md）——**数据安全**：先整备工程目录（tmp/clip-round-20260919/proj-backup）；磁盘评估＝主工程未受损（496 条），**autosave 边车被 15 条剪辑子集污染**（恢复逻辑默认采纳较新 autosave=用户看到的"只剩 15 条"），已隔离至 quarantine-clip-overwrite-20260919（留原件）。**P0 根因**：①generate/restore/delete/上移叠加轨经 remap_cues **物理改写 project.cues**（区间外 481 条丢弃，返回只能把幸存 15 条加回 120s 偏移——首条 00:05.367→02:05.367 与截图逐字吻合）；②remap 后 ASS 事件=序列时间而 mpv mapped 模式时钟恒**源域**→剪辑模式视频字幕永不命中；③autosave 持久化捕获 project.cues→片段覆盖工程。**修复（834a82a）**：`projected_cues` 双域投影——project.cues 永远全集+源时间，timeline 域（列表/时间轴/active/导出）+ source 域（mpv 原生 ASS）；派生 id "源id#段id" 解析回源（同源多实例区分、跨界只裁边）；序列命令不再触碰字幕；编辑回写按源 id+计时域映射；revision store render=source 域/persistence=全集；导出=当前活动序列。**真机审计 22/22**（verify_clip_roundtrip_headed，真实 mpv sub-text 探针：剪辑模式字幕真实可见、seek 域差 5ms、10 次往返稳定、剪辑态保存重开可返回、导出域正确）。**P1 轨高整合（2769f3d）**：独立 rail 退役（红色大把手+V/A/字常驻文字被用户否决）；右缘只留滚动条一列（无溢出常驻），分界把手=3px 直绘与边界对齐（低对比/悬停播放头色），画布分界线共享状态；像素验证高饱和占比 0.000。**P1 候选（8c0a300）**：截图候选实为 **LLM 失败本地回退**（title=首句截断、137/1.71x/93/1=best 单窗 raw+模式**命中次数**）；修=cluster_stats 簇级唯一统计源（真实条数 funny/chaos_count）、本地回退诚实化（时间范围+待核实+台词摘录+热度证据声明，origin=local 徽标）、LLM 输入提额（24→40/120+簇级）、subtitle_context 随候选持久化、prompt 增补（主播 vs 弹幕/画面勿臆测/统计只进底部）、重生成保留 status、evidence 永不可见存量 bug 修复；真实素材对照：截图簇新形态=361 有效/478 原始/5 窗/2.5x/叹 104 条。**EXE（8c0a300 Dirty=False）Build Truth 644/345/4 零差、冻结冒烟 5/5、--playback-audit 全 PASS**（旧包 dist-prev-23de965-prebuild）。候选 LLM 侧真实调用待用户真机（dev 无密钥）；p66×2/p8c×1 存量失败与本轮无关。



**2026-09-18 术语库完整建库+全局任务状态+预览重做轮（用户九大节三截图，837f9e1…交替重试，EXE 已重建入位）**：三问题根治——①**任务状态全局化**：老 bug=`_update_worker` 挂 dialog 实例+`refresh_current_game` 无条件重置按钮（切词库任务隐形/按钮重亮/点击才报"已有任务"，截图复现）；新 `glossary_task_manager.py`（任务独立身份 task_id/游戏/模式/AI/启动时间/阶段/批次/候选计数、串行队列并发=1、同游戏+模式去重、迟到回调 task_id 代次丢弃、取消保留检查点可"继续"）；术语库页常驻任务栏（游戏·模式·阶段·批次 i/N·1s 耗时·>20s 无事件提示·查看/取消/继续/×移除，retainSizeWhenHidden 固定槽位对齐 agy 复审 0px 偏差）+按钮语义（本游戏任务在跑=「更新中（查看任务）」，其它游戏可发起即排队，重复发起去重并带入实时候选视图）+完成归属正确（当前页在原神，toast=「绝区零完整建库完成：新增 N·别名补充 M」）。②**清单式完整建库引擎 `glossary_build.py`**（与 VI 轮"一轮自由检索 64 词"不同）：目录发现（1 次带搜索，契约失败带纠正重试）→程序抓取（≤8 页，名单页优先+biligame 8s 节流+空变体交替重试页面/api.php×3 间隔 20s）→**确定性收割**（biligame 图鉴/筛选页 `title="名称"` 属性=名单本体，实测 55/59 含全部 3.2 新角色）+页面文本 AI 抽名（≤2 段×16k/页，**程序包含性验证：名称必须原词出现在页面文本**，f3-f7 累计丢弃 100+ 模型联想词）双路合并（AI 行命中种子升级别名/分类）→社区用语补搜（1 次带搜索）→diff（跨游戏同名标记不默认采用）；**页面段粒度检查点**（%LOCALAPPDATA%ByteASR\glossary-build-tasks，取消/失败/限流后续跑不重复付费调用，f10 401 中断→f11 续跑 76 候选实测）。③**预览重做**：780×640→1180×760 大窗+QAbstractTableModel（200 行全量/筛选联动详情区不残留）+来源短站点列（完整 URL 详情区可点）+变化/分类/文本三筛选+「选择已核对的核心词」（跨游戏/无来源排除）+「取消全选」文案+应用所选(N) 实时计数。④**数据质量**：qn 归一键扩引号+间隔号（「11号」=11号、零号·安比=零号安比；主表引号变体合并、自重复别名不展示）；马娘方向=canonical 只能来自目录核对（page_verified），昵称只能进别名。**验证**：新测试 30+（引擎/管理器/模型/UI/去重，含截图问题1回归：切库后任务栏可见+按钮语义）分文件全绿；headed 交互 26/26×两轮（切库/排队/取消/继续/归属/幂等/实时候选/200 行预览），agy 视觉审查 6 项→修复→复审 PASS；**真实联网 8 轮**（f1-f14，Grok）：单轮最终词库覆盖 89.83%（53/59=内置 72∪候选，独立基准 baselines-vii.json 自行检索 3.2/59 名单），未实装负例 0 泄漏，f6 定向收割 243 名/单轮最高 359 候选；**BWIKI 反爬对引擎连发会话非确定性降级**（567/空卡片变体/api 非 JSON；前台同代码复刻时好时坏）→名单页当日未能在单轮内全量落地，机器已备齐（名单优先/节流/旁路/交替重试/检查点续跑，前台验证 55/59 能力）；**冻结 EXE 有界面真实联网闭环 PASS**（`--glossary-update-ui-loop`：真实 UI 36.5 分钟 359 候选→任务栏 7 截图→预览 358 行→核心词 307，默认不写库）；隔离前后核验 8 游戏零污染（绝区零仅隔离副本归零起点）。见[计划](../../exec-plans/completed/2026-09-18-VII-glossary-fullbuild-taskstate.md)。

**2026-09-18 VIII · 五问题批：波形缩放失真/三轨独立调高/FLV缩略图终局/并行框主题/AI断句句内空格（23de965，EXE 已重建入位）**：用户五项反馈全链闭环（复现素材＝VII 轮同工程 6.4GB/1:29:46 蓝色星原 FLV，播放位 01:09:25.362；plan：exec-plans/completed/2026-09-18-VIII-waveform-zoom-trackheight-filmstrip-theme-refine.md）——①**波形跨缩放失真双根因**：绘制端逐视图 AGC（gain=0.72/可见窗口峰值，缩小视图必含全局峰值→普通语音≈1px"平线"、放大安静段又×4，同一声音强弱漂移 5.5 倍）→ 改**绝对 dBFS 显示标尺**（`waveform_db_heights` 下限 48dB：数字静音仍平线、-20dB 弱语音清晰、缩放恒不变强弱）；叠加 choose_level covers() 以容器时长为终点+slack≤50ms——真实 FLV 音频早于容器 5036ms，整段视图恒判不覆盖→永久跌回 outline 稀疏级（57.3s/桶、0.5s/56s 采样＝平线主数据源；实测同参数旧选 outline、新选 lod4）→ 完整缓存请求终点钳到音频实际覆盖+整桶 slack（未完成缓存保留 outline 回退设计行为，测试锁定）；部分覆盖前缀按时间定位不再拉伸。②**三轨独立调高**：右侧常驻 rail（30px，V/A/字三段与实际泳道纵向对齐，拖动实时/双击恢复该类/右键恢复全部，TimelinePalette 主题色）+泳道分界线拖动（±6px 命中、SizeVerCursor、调上方轨，Premiere 语义）双入口共享 `_track_height_overrides`；几何全部 getter 化（默认 58/36/量化档逐像素不变）；`studio_state.timeline_track_heights` 持久化重开恢复；视频轨头按轨高居中（58px 下与旧硬编码逐像素一致、<52px 隐藏名称行）；字幕区自带滚动不撑大 widget 最小高。③**FLV 缩略图终局根因＝身份错位**：collect 侧路由 optimized/proxy 身份建 key/解码 vs paint 侧查 canonical 原始 FLV 身份，**两侧身份永不相等→解码出的格子永远画不上**（III 轮"23 张送达"只验证了送达；本轮 headed 视觉审查+paint 口径查询抓到）→ key/身份统一按 canonical 路径+FLV 优化副本解析移入解码 worker（`_decode_source`：未就绪 1s 退避不计失败、remux 失败退回原始文件）、proxy 退出缩略图链（内容域寻址语义错误+重建连锁换 key）；叠加 failed 键永久化改 3 次退避重试+空图泄漏 completed 改计失败+av.open 1s→3s+FilmstripDecode 可诊断 trace。④**并行运行中框主题**：MainWindow 两个同名 `refresh_theme_palette` 后者覆盖前者，刷新 active_tasks_label 的版本成死代码（建页拿到当时主题再无人刷）→ 合并唯一定义+静态防再犯测试。⑤**AI 断句句内空格+真实停顿**：prompt 扩三类位置（句首应答后/连续重复应答间/句末独立语气词前，典型样例「对对很不错啊嗯→对 对 很不错啊 嗯」——**真实工程 cue263 原句在列**）+pause_hints 词级停顿证据进 payload（无证据不臆造）+evidence 持久化 words（additive start_ms/end_ms，激活词级拆分时间分配）+护栏硬化（已有空格处拒插/尾随空格拒/句末助词吧呢嘛啦入锚点）+QC 空格杀手豁免（normalize_safe_text/TextQualityRule 语气字后单空格不清洗；纯语气词 cue 不被重复/碎片合并拼回）；SRT/ASS/保存重开空格存活实测；**真 LLM 调用待用户真机（dev 无已配置密钥，与 III 轮同口径）**。验证：新增/扩展 39 测全绿+宽回归（时间轴 67/9-9、p8a 9/9 含补 8x 轮存量 set_speed 测试债、修误删 VIDEO_CLIP_TRIM_HANDLE_PX）；headed 真机三轮 10/10（真实工程副本：整段视图 lod4 非平线、三档 zoom 峰值高度 Δ≤0.02px、缩略图头/中/尾 paint 口径 7/7+视觉确认游戏画面 ~90% 填充、轨高+rail+grape 主题）；**EXE（23de965）Build Truth 644/346/4 零差异**（Dirty 仅并行任务 docs）、冻结 FLV 冒烟 5/5（隔离冷 remux 24s/波形 34s）、`--playback-audit` 全 PASS（1x 实速 0.9977/零回零/拖拽钳界/无速度失配），已入位 dist/2ByteASR，旧包 dist-prev-837f9e1-prebuild。注意：本轮期间另一会话在本分支并行提交术语库 b7c3230/1b9ee7c（无文件冲突）。

**2026-09-18 VII · 截图工程实测：8x 加速终局根因（坏代理 16x 塌缩）+ 播放头无限越界修复，EXE 已重建入位（2f15c6c）**：用户在**新工程**（`未命名工程` 96ed598c…，素材 `2026-09-17 19-58-58 玩蓝色星原三测第1天！.flv` 6.40GiB/1:29:46/0 字幕）复现两问题，且上轮 38323b4"闭环"未进用户 EXE——**dist 当时是术语库轮重建的 786e20d（17:11 构建），不含 19:35 提交的 8x 修复**；本轮先证版本再定位：①**P0 实测机理**＝该工程缓存 `seek/v2/3b5f37f6…/optimized.mp4` 视频流 time_base=1/16000，a1c3577 生成器（无 38323b4 规范化）产出 **continuous.mkv 容器时长 336.362s**（应 5381.5s，塌缩 16.02x=16000/1000）；mpv 绑坏代理后用户会话健康样本实测无 seek 自发跳变（+57s/s、+108s/s），**11:45:59 obs=336346ms 恰卡坏代理 EOF**；音频引擎独立读原始 FLV 1x → "UI 1x/视频狂奔/音频正常"三分离。②**P1**＝时间轴全部指针定位入口（scrub 按下/移动/释放、标尺/选框/视频轨/片段点击）`_x_to_time(原始x)` 直写 playhead_ms 仅 max(0,·) 无上界，拖出视口右缘线性外推 → 无界棘轮（1.5h 拖到 3h）。修复（6f1841a）：`_bounded_time_ms()` 统一钳到工程时长（=max(序列/片段/cue)，合法更晚内容可延长；无工程不设上界）；**采用门拒删坏代理后 sync-map 缓存命中也排期重建**（原早退=坏代理删了永远没人重建），`_proxy_failures` 失败记忆防无限循环；顺带修 audio_engine 7c4fb89 潜伏 bug（`_draining`/`_request_generation`/`_last_payload` 只在 set_av_sync_map 初始化，synchronize 先到即 AttributeError——test_round30/test_p8a 存量红）。新增 `--playback-audit` 自检入口（真实工程/真实缓存/真实 mpv，**速率判定直接采样 mpv time-pos 差分**——offscreen 假窗口下本地时钟外推会跑出假 1x，时钟绿≠视频真在播）。验证：5 新测试+相关回归 143 绿；**真实字节级**重建 5381.554s（Δ18ms）双流 1/1000、真实坏产物时长门拒用（delta 5045174ms）；dev 有头 19/19（rate 1.0005x/1.0019x）；**EXE（2f15c6c，含 38323b4+本轮）Build Truth 零差（654 输入/346 编译）、冻结冒烟 5/5、staged 与 dist 日常入口 `--playback-audit` 各 19/19**（头部 0.9995x/中段 1.0005x 真速、片尾停 5386.57 不回零不循环、拖拽 7412 万 ms 钳 5386572）；用户缓存坏代理已被 app 链自愈为 v2 标记好代理。旧包 dist-prev-786e20d-prebuild。见[计划](../../exec-plans/active/2026-09-18-playback-8x-timeline-bounds.md)。

**2026-09-18 II · P0 "UI 1x 画面 8x"+多次 seek 回零修复（38323b4，EXE 未重建）**：真机日志取证定案——①8x=**换绑速度迁移缺失**：mpv 控制器跨识别 reload 存活，loadfile 换绑不重置 speed，识别前 2x 残留 vs 重载后传输层 1x → 视频快/音频字幕 1x → 传输追随器每 tick 纠偏 seek 形成 2.0→163x 失控风暴（MEDIA_CLOCK_POSITION 采样实测）；②回零=**`max(0.0, nan)` 返回 0.0** 的 Python 陷阱：NaN/非法映射目标在钳位层静默变 seek(0)（§10 预言路径实锤）；③另修代理真 bug：optimized **MP4** 流 time_base 1/16000/1/44100 下 PyAV 模板 mux 时间戳塌缩（时长 2.4s/12s），新增时长采用门当场拦截——`build_continuous_proxy` 先 ffmpeg -c copy 规范化 1/1000 MKV 再折叠（包数逐一致 360/518、时长 12.004 精确）。修复：换绑/加载显式压 speed 回传输层；canvas `_playback_time_domain`（source|content）属性化，proxy=内容域恒等绝不二次过洞映射；[SeekTrace]（reason/project/mapped/domain/clamped/blocked）+ NaN/负映射**阻断+暂停**绝不回零；[PlaybackClockDebug] 10s 窗口 UI vs mpv speed 失配即点名；代理构建/adoption 双点 ffprobe 时长验证（2s 容差，8x=0.125 比例直接拒）+ `continuous.json` v2 标记。真机 18.4GB 驱动实测：**代理绑定 1x 播放 20s 速率 1.00x、mpv speed 恒 1.0、100 次随机 seek（含 01:38 洞簇）0 次回零、无失配 trace**；真机代理 14508999ms 验证通过已补 v2 标记。新测 5 项（rescale/8x 塌缩拒用/双映射旁路/回零阻断/换绑压速）+ 代理/识别/预设全回归 84 项绿。见[计划追记](../../exec-plans/active/2026-09-17-avsync-subtitle-refresh-model-order.md)。**（VII 轮追记：本轮机理③的 16x 变体在真实 6.4GB 工程实锤，修复与采用门已随 2f15c6c 进入用户 EXE。）**
**2026-09-18 VI · 术语库 AI 联网更新真实闭环轮（fd2dc89+786e20d，EXE 已重建入位）**：接 IV 轮"未验证"两项——①**双路线真实联网**：Grok CLI（oauth，web_search 工具结果包证据）+ Antigravity CLI（修 2 个真根因后 search_web 真实执行：stdin 前缀硬编码 Do-not-call-tools 使 enable_search 静默失效→search 分支强指令；step DONE 无 output 体也算证据）；四轮迭代：r1 无来源+类别失效→prompt 版本新增优先+来源类别必填+配额→r2 类别好但 0 来源→64 词/16k 输出专用 glossary_update 预算（120词/4k 下模型丢弃全部可选字段）→r3 仍 0 来源→normalize 兼容 sources 字符串数组（模型实际返回形态）→**r4 起 64/64 全带真实来源**。②**质量（基准评估前固定）**：绝区零 实装新增 7/7+未实装 0 泄漏（塞维里安/菲欧妮经核实 3.3 实装，软件不推荐=正确）、角色名录 59/60、机制 18/20、社区 6/6；原神 7.0 实装 2/2+预告未实装 0 泄漏+650→750 增量安全；终末地 近期 3/4；来源抽查 6/7 页面支持+1 反爬降档。③**产品闭环 UI 7/7**（真实点击全链：预览 63 行→应用 1→133→撤销 132 条精确回退→全局 AI 未动）+失败注入 7 项+局部回归 10 文件 108/108。④**冻结闭环**：新增 --glossary-update-self-test 无头入口，EXE 真实联网 62 候选 62 来源（鹰角官网/wiki/百科）296s exit-0；Build Truth 638/341/1/4 零差异，EXE 12,709,245B/SHA `6260aa64…`，旧包 dist-prev-d39bbae-prebuild。⑤**隔离与保护**：子进程 LOCALAPPDATA 四路径核验+真实词库前后 sha256/逐字段一致（803 映射）+测试隔离缺口两处修补（apply 会话曾写真实目录已清理）。Provider 结局：A类 Grok/antigravity CLI；bailian 密钥 401 待用户；Gemini HTTP 无密钥；deepseek/openai C类。费用：Grok 全量更新实测 ~$0.47/次（台账 tmp/glossary-live-round/call-ledger.jsonl）。

**2026-09-18 V+ · 模型工坊评分产品方向纠正：参考指数三层结构（源码+测试完成，EXE 重建见文内末尾追记）**：用户纠正上轮过度限制——"只有主基准组能上卡/无本机测试不显速度/API 无同组成绩不给分"导致大量"—/待测"。本轮落地**严格管理原始证据、灵活生成产品参考分**（plan 同文件追记节）——①**第三层「2ByteASR 参考指数」**（`model_benchmarks.py` `_REFERENCE_INDEX` ref-v2-2026-09-18）：direct 公开换算 / calibrated 跨表校准（**turbo 双榜锚**：OpenASR WER 7.83 vs AA 4.6 比值 1.70、RTFx 200.19 vs SF 170.9 比值 1.17，英语统一到 AA 尺度 MAI 2.0%=100 参照）/ tier 5 分粒度档位 / same_family 同系换算 / official 官方环境参考；估算分显示"约 N"+每条 label/reason/detail/sources 可追溯；严格与估算永不混标；参照目录固定不随搜索/筛选/安装态变化。②**重新检索纠正**：Artificial Analysis 非流式榜单（AA-WER v2，英语 ~8h 三集加权+whisper 归一化；SF=音频时长/API 响应耗时含网络 7 天中位）第一手覆盖 API 卡——**MAI-Transcribe-2 WER 2.0% 榜内最佳/SF 323.6、Groq turbo 4.6%/170.9、GPT Transcribe 3.3%/40.8**；上轮"API 全家族无公开数据"结论错误已纠正。③**覆盖恢复**：中文准确度 16/19（canary 明确"不支持中文"、omni_asr 真未知有具体缺口、qwen_aligner 走对齐精度 AAS 100 不混 CER）；速度 18/19 有公开参考分（canary RTFx418=100 定标；qwen_aligner 无公开对齐速度=唯一速度缺口；custom 按配置型号别名匹配）；API 卡全部有分且未配置密钥不影响。④**API 型号解析**：活动 provider 用已保存 qwen_asr_api_model 否则预设默认；同系别名命中标"已按当前型号（托管路由未验证）"；未收录型号标"按预设默认给参考"（whisper-1=large-v2 与 gpt-transcribe 不同模型已从别名表剔除）；custom 未知型号显示"配置已知型号后显示参考分"，绝不默认给 50/80/90。⑤**UI**：卡片/详情恢复"2ByteASR 参考指数"标题（场景名随动）；估算分带"约"；速度不再整列"待测"；技术说明三层分区（官方 Benchmark 原始记录 / 2ByteASR 参考评分及推导（全场景+缺口+参考版本）/ 本机测试记录可选）+原严格同组依据区保留。测试：新增 test_model_reference_index 20 项+2 处存量断言更新，工坊批次 162 通过（round38 既有失败 stash 复核仍为 HEAD 存量）；offscreen 视觉验证 v2_*.png：本地卡约80/97/100/88/约78/约75/约70/约60 全恢复、API 页签未配置密钥有分、布局无破损。**EXE 已重建入位 dist/2ByteASR（日常入口根 2ByteASR.exe 启动器不变，即开即用新评分）**：12,706,559B / SHA256 `9f1b3e29…aa1843`，Git d39bbae（Dirty=True 仅构建时 docs 未提交，冻结代码与提交一致），SourceSHA `74738a66…`（649 输入），Build Truth 637 原文件/340 编译模块/1 spec/4 主题资源零差异（冻结冒烟后复验仍零差异）；冻结 FLV 冒烟 5/5（MEDIA_OPTIMIZE 9.1s/WaveformLOD 全阶段/无残留 ffmpeg/优雅退出/trace 齐；冒烟写入包目录的 startup log 已恢复构建原貌）；新模块 model_benchmarks 已核入冻结包。旧包备份 dist-prev-a297c0f-prebuild。

**2026-09-18 V · 模型工坊联网核实+基准组相对评分替换占位值（源码完成，EXE 未重建）**：工坊卡片"准确度/速度"不再用硬编码占位表（`_REFERENCE_INDICES` 已删），改为**联网核实的同来源同协议基准组**换算相对分（plan：exec-plans/active/2026-09-18-model-workshop-verified-benchmarks.md）——①**新数据层 `twobyteasr/model_benchmarks.py`**：5 比较场景（中文通用/中文长音频·多人/中文方言/英语/字幕时间轴·对齐，默认中文通用）×14 基准组，全部 2026-09-18 官方来源核对（FireRedASR2S/Qwen3-ASR/MOSS 官方 README 同表、SenseVoice arXiv Table6、Paraformer ModelScope 卡 v2.0.4、HF OpenASR 官方卡自报）；公式 `round(100×sqrt(组内最佳/当前))`（错误率）/`round(100×sqrt(当前/最佳))`（RTFx），绑定场景+基准组+参照集合+公式版本 rel-sqrt-v1；**每（场景×指标）只一个主组上卡**（FireRed 表与 Qwen 表同场景数字绝不并排成榜），组内最佳取全表含外部系统（Doubao/GPT-4o/Gemini 等），单来源组不上卡分；缺失不编分（不造 0/50/100）；纯数据纯函数、断网可用、渲染路径零计算。②**数字修正**：Paraformer 卡片现值（AISHELL-1 1.95 w/o LM、AISHELL-2 2.80/2.85、WS 3.57/6.97/6.74）+RTF 0.0251(V100)；SenseVoice 补论文全套（AISHELL-1 2.96/WS 7.44·7.84/LibriSpeech 3.15·7.18+70ms 延迟）；whisper-turbo 补官方卡 OpenASR（Mean 7.83/RTFx 200.19）；qwen_local 补中文集行（AISHELL-2 2.71/WS 4.97·5.88/Fleurs-zh 2.41/KeSpeech 5.10 等，LibriSpeech 明确标英语 WER 不与中文 CER 混排）；funasr_nano Qwen 复测值与自报值两套管线分行保留（Fleurs-zh 3.51 vs 2.56 不合并）；四处"参考 Accuracy/Speed"假指数文案改基准事实。③**UI**：「排序与筛选」弹层加比较场景单选（QSettings 持久化，切换不改排序/筛选/安装态，搜索后分数不变）；卡片/详情/技术说明/无障碍文本全链路接场景；时间轴对齐类模型"准确度"改"对齐精度"（AAS 33.1ms，不与 CER/WER 混算）；技术说明新增「评分依据」区（组/口径/来源 URL/核实日期/公式/外部参照）；速度全链路"待本机实测"（官方 RTF 硬件各异仅参考行，FireRed README 示例 RTF 明示非正式基准不参与排名）；groq_api 复用 turbo checkpoint 的 OpenASR 准确度并标注托管未实测。④**测试**：新增 test_model_benchmark_scoring 22 项全绿（同组最佳=100/单调/零值非法值/单来源组/主组唯一/场景切换/AAS 不混 CER/API 不编分/纯函数稳定）；更新 4 个存量断言；工坊批次 106+progressive 17 全绿；offscreen 视觉验证卡片/详情/技术说明/五场景切换无布局破损（证据 tmp/workshop-bench-20260918/）。**新候选结论**（接入优先级）：Step-Audio-2 mini（中文 CER 3.19 均值但 7B/vLLM/无时间戳，高成本质量候选）>ElevenLabs Scribe（99 语言+词级时间戳+说话人，MOSS 同表 AISHELL-4 19.58）>Gemini 转写（prompt 时间戳/说话人，中文 WS 不突出）>gpt-4o-transcribe（英语最佳 1.39，中文落后）；不接入：MFA（中文 AAS 161.1 vs qwen_aligner 33.1）、WhisperX（默认对齐无中文）、parakeet/titan（英语专用）、Deepgram/AssemblyAI（中文弱）、MOSS Pro/Fun-ASR-7.7B（闭源）。**存量提醒：test_round38 alternate_primary_segments 在干净 HEAD cd9afee 复现失败（best_alternate_window 返回空），属术语库轮工作区，待其收口修复**。待用户真机过目新评分口径；EXE 未重建。

**2026-09-18 IV · 术语库统一/AI 联网检索 Skill/Studio 待学习闭环/识别记录恢复（cd9afee，EXE 已重建入位 dist/2ByteASR）**：用户四诉求全链落地（plan：exec-plans/active/2026-09-18-glossary-ai-search-learning-history.md）——①**术语库主列表统一**（a26e6ae）：取消"内置参考"折叠区，builtin+learned 合并进统一 QTableView 五列（术语/分类/来源/状态/操作），同规范词去重来源叠加，分类全中文（profile 17 英文 key 映射），搜索+分类+状态筛选常显，空态区分"没有符合筛选条件"vs"还没有词库"；隐藏参考词持久化 `games[identity].hidden_reference_terms`，管线 `load_active_game_lexicon_names`/`builtin_reference_terms_for_game` 默认排除隐藏（识别弱候选不再出现，AI 更新/内置收集不复活）；统计口径统一 108 词条（旧 152=59+21+72 原始和，标注原始资料记录数）；真实验证绝区零 108 行默认展示。②**待学习闭环**（7b671c6）：阈值 3→1（单次修正即可见）；schema v3 evidences 按 token 计数（v2 迁移不膨胀）；命令级 learning_observer（USER_EDIT/SEARCH_REPLACE 才学习）——打字链 undo 按 after_text 不成立的 token 精确回退、redo 幂等、双链撤销互不影响；查找替换三入口 origin=search_replace 直接记 (needle→replacement)，regex/整理/AI 清理不学习；set_text 非人工 origin 推进基线（机器编辑不冒充人工）；接受保留"Studio 手动修改/手动查找替换（用户确认）"来源，已确认条目证据清零保留确认记录；真实 SubtitleStudioPage 集成 6 测。③**AI 联网检索 Skill**（d1af3ef）：glossary_skill.py 能力探测（grok/antigravity CLI、bailian=服务端搜索，无则如实报 unsupported_search）→结构化契约（SSRF 安全来源/分类归一）→差异分类（新增/别名补充/与确认纠错冲突/暂不能核实，默认勾选策略分级）→apply 走 add_learned_mapping 幂等→glossary-update-history.json 会话可撤销；search_evidence 门槛（无实际检索证据整次中止，绝不无证据标"已联网核实"）；页面 AI 服务/模型选择器复用已配置凭证（settings 深拷贝仅本次覆盖）+联网更新/批量队列（顺序/取消即停/逐游戏结果互不影响）+更新记录入口；SKILL.md 按仓库约定（.agents 不入库）；入库词进入 polish 词表链有测试锁定（learned_canonical_terms+prepared_learned_mappings+确认证据）。**未验证：真实联网检索需用户已登录 CLI 会话真机点按验证**。④**识别记录为空根治**（f03b3aa）：根因=报告写安装目录 reports，每次重建 dist 旧包挪 dist-prev 历史全留在旧目录；修=REPORT_ROOT 迁 %LOCALAPPDATA%ByteASR
eports（跨重建存活）+安装树只读 legacy 根+多根扫描身份去重（stem+media+started_at）+同媒体新任务旧报告时间戳归档+"重新扫描/修复记录索引"（dist-prev 发现含 dev/frozen 双路径，复制导入原件保留，坏文件计失败）+侧栏高亮复位；**真实验证 56 条历史恢复（含 dist-prev 9-17 蓝色星原报告）0 解析失败**。测试：新增 4 文件 32 项，分文件全绿（跨文件同进程存在既有 Qt 污染，项目本就分文件跑）；真实 UI 验证脚本 11 项全过+3 截图视觉审查。坑：LEARNED_TERMS_PATH/REPORT_ROOT 是 import 常量，测试 monkeypatch setenv 无效必须替换属性（首轮测试曾误写真实词库 2 条隐藏词，已当场恢复 803 条映射原样）。

**EXE 已重建入位**：官方 -Clean 流程 92s，Git `cd9afeea`（dirty=true=并行模型工坊任务未提交文件一并入包，构建前后确认其静默且编译通过；详见 plan）；Build Truth 637 原文件/340 编译模块/1 spec/4 主题资源**零差异**；EXE 12,694,266B / SHA256 `982fff75810246cc5c952fba7a201a9a2556f96ec4d514a8cde98d18f6e39d05`；冻结首启冒烟（隔离 env+WM_CLOSE 优雅退出）exit-0、零孤儿进程，运行期残留清理回构建原貌；旧包备份 `dist-prev-969b94b-prebuild`。待用户真机验收（尤其联网更新真实检索）。

**2026-09-18 III · 五问题回归修复：工程库懒加载/播头连续跟随/跳转与字幕/FLV缩略图/AI断句（969b94b，EXE 已重建入位）**：用户实测五项闭环——①**工程库卡几秒**=GUI 线程同步建全部卡片+同步封面解码 → 分批创建（8/批 QTimer 链+generation 失效）+封面后台 QImage 解码（新信号）+空工程判据需已确认摘要；真实 49 工程库首屏 27ms、全量 4.4s 后台。②**时间轴 6 秒一跳**=播放头本身 18Hz 健康（1088 次/60s 零长隔），是 `reveal_playhead` 翻页跟随在 ~11s 窄视口下每 6s 跳一页 → 新增播放态 `follow_playing_playhead` 连续微滚（598 次微移/40s，抓取不抢回；暂停/seek 仍单次翻页）。③**跳转 2-3s+字幕异常**：dev 六点位全链健康（时钟 142-731ms/首帧 86-343ms/正确字幕 218-1022ms，交接与兜底正确），修 advanced 目标 cue 在 seek 当拍预约渲染；长会话退化（用户连用 11h/3159 seek）待新 EXE 复验。④**FLV 轨道无缩略图**=打开期禁用 `thumbnail_requests_enabled` 后全代码无恢复点（全天 0 缩略图事件）→ open 收尾恢复+开关重勾恢复；真实 FLV 4.3s 内 23 张送达。⑤**AI 断句**：LLM 只返回原文字符索引（守恒构造保证）+护栏（每段≥3字/语气词白名单/反例五连全拒）+词级证据时间分配（占比估算显式标记）+撤销宏+幂等+失败保真；工具栏"AI 断句"入口（选中范围/全工程）；必过样例 917 拆分/919 句内 U+0020 真测试 14/14。宽回归触及面全绿（8 提交）。**EXE 12,644,442B/SHA `9eac2e29…`，Git 969b94b Dirty=False，Build Truth 634/337/1/4 零差异，带洞 FLV 冻结冒烟 5/5，已入位 dist/2ByteASR**（旧包 dist-prev-070404f-prebuild）。录屏 tmp/perf-round-20260918/session-recording.mp4（39.2s）。待用户真机复验（尤其长会话跳转与断句 LLM 真调用）。见[执行计划](../../exec-plans/active/2026-09-18-entry-motion-flv-perf.md)。

**2026-09-18 II · 进入速度/动效/FLV 流畅度轮 + 工程库批量删除（7f0b653，EXE 已重建入位）**：用户诉求四项闭环——①**工程库批量管理**：工具栏"管理"按钮进入选择模式（卡片/紧凑列表双视图整卡可勾选）→"选中空工程"（0 字幕且无源媒体判据）→确认批量删除（仅 unlink .2byteproj+清最近记录，不动媒体/缓存），Esc/完成退出。②**进入路径**（用户 EXE 日志 STARTUP_OPERATION 还原两大块）：review_model_build 1322ms=QC 全扫 3839 cue 同步阻塞且推迟首帧（mpv 1384ms 已 loadfile、首帧 IPC 等 GUI 线程到 2756ms）→ 修=QC 纯函数 lru_cache（672→334ms，issue 数逐一致）+**分片扫描**（400cue/片 QTimer 链、token 失效重扫、sync 参数给测试）→ 阻塞 581-1322→6-24ms；project_recovery 每次为指纹比对完整解析 9MB autosave（438-710ms）→ 修=官方对象直传 + **autosave 指纹边车** `.fingerprint.json`（写入期 content_fingerprint+project_id，mtime 新鲜性校验，旧文件回退全量）→ 12-114ms。dev 源码 5 轮真机：READY/首帧 2.4-3.6s、close 72-288ms、QTimer/threads 无累积。③**FLV 残留卡顿定位**：源码真机复用已有 18.4GB continuous proxy 实测——正常区间 120s/跨洞区间 120s（穿 5902-5908 四个 ~1s 联合洞）/字幕密集段 60s 全部 **0 位置停顿、0 解码丢帧、vf 60fps、0 underrun**；顺带发现并修复**开工程后首次跳转被换绑吞掉**真 bug（original→proxy 换绑链用旧时间轴播放头，5872s 落 7061/0 两轮复现；修=换绑采纳 `_active_seek_trace` 挂起 seek 目标，五连 seek 123-393ms 全精准）。④**诊断与 I/O**：[PlaybackPerf] 旧属性名 drop-frame-count/vo-drop-frame-count 在捆绑 mpv v0.41 **不存在**（IPC 实测）→ 换实测有效属性（decoder-frame-drop-count/frame-drop-count/vo-delayed-frame-count/estimated-vf-fps）+窗口增量+N/A 语义+播放期持续发射；MEDIA_CLOCK 心跳 1Hz 降采样（暂停/倍速/属主/换源立即落盘，549MB 日志主因）。动效：面板展开 240→180ms/收起 150ms。新测试 14 项+回归 141 绿（test_studio_ui 3 失败经 070404f 基线对照为存量；p25_2_12_3 waveform_progress_signal 断言为上轮遗留补齐）。**EXE 12,629,408B/SHA `97456df2…`，Git 7f0b653 Dirty=False，Build Truth 632/335/1/4 零差异，带洞 FLV 冻结冒烟 5/5，已入位 dist/2ByteASR**（旧包备份 dist-prev-070404f-prebuild）。新记 KI-38（关闭期 teardown 竞态噪声）。待用户真机主观验收。见[执行计划](../../exec-plans/active/2026-09-18-entry-motion-flv-perf.md)。

**2026-09-18 · 三问题闭环并重建 EXE 入位默认包（a1c3577）**：正式 staged 流程 205s，Build Truth 632/335/1/4 零差异（工作区全净 dirty=false，644 输入）；EXE 12,622,004B / SHA `98168290…b59708a1cb7`，包 16,297 文件。冻结验收升级带洞 FLV 全链：remux→AVSyncCheck→**continuous proxy 冻结形态构建成功**（continuous_proxy_ready 1.2s）→渐进波形全阶段→无残留 ffmpeg，staged+默认路径两跑全绿；波形完成阈值改按工程时长推导。旧包 68a328f 备份 dist-prev-68a328f-prebuild。修复内容：①**P0 预设后其它字幕消失**=渲染层——web 主题预设把全项目翻到 advanced 路由后，advanced cue 被从 live ASS 编译剔除（ass_event_count=0），逐 cue 等 web 发布（250~400ms/失败即隐身）；数据层无恙。修=advanced cue 常驻 live ASS 轨做 LIVE 近似兜底 + 所有权层无帧回退 NATIVE（复用防双渲染换轨）+ [SubtitlePreset] 日志。②**P0 播放卡顿**=洞呈现+绑定保守——新增 **continuous playback proxy**：PyAV 包级 stream-copy 把 14 个联合洞从时间戳折叠（每流独立洞表/洞内散包钳制/dts 单调/flush 包跳过），真机 18.4GB 扫描 10.7s+构建 30.5s、包数逐一致、时长 14553.9→14509.0s、复扫无洞；playback_source 驱动 remux→扫描→代理全链自换绑（[StudioPlaybackSource]；代理绑定时 AVSyncMap 折叠恒等+手动校正；缩略图同源）；[PlaybackPerf] 10s 窗口 seek/丢帧计数（连续播放只切换才 seek 的机制未动）。**用户缓存已生成 continuous.mkv，下次启动自动生效**。③**P1 剪辑助手**：滚轮一格 960px（ScrollPerPixel 把 singleStep 派生成整卡高）→SmoothCardList 110px/notch、触控板直通；分析 prompt/schema 重写（event_summary 事件概括/clip_reason 编辑判断/hook/context_required/证据降权/敢说"不值得"）；卡片重设（hook→为什么值得剪 accent section→发生了什么轻 section→单行观众反应→2×2 动作，弹幕原文入详情，卡高 221~235px，agy 评审修 section 同级与按钮挤压）。新测试 12 项+回归 178 过全绿。见[计划追记](../../exec-plans/active/2026-09-17-avsync-subtitle-refresh-model-order.md)、[studio 架构](../../architecture/studio.md)。
**2026-09-17 II · 长FLV音画同步/识别交接刷新/模型列表会话稳定（源码完成，EXE 未重建）**：三个真机问题闭环——①**A/V 不同步根因定案**：真实 4h FLV 有 14 处 A/V 同位联合 timestamp gap（断流两路时间戳同跳，累计 45.2s，首洞 1:38:22）；时间戳本身健康，错位来自 mpv（时间戳域 master）与连续解码消费（ASR/音频窗口=内容域）的分歧。修法=`avsync.py` AVSyncMap 内容↔时间戳映射，mpv 观测/seek/loadfile 与音频 `-ss` 单点翻译，工程轴=音频内容域；洞扫描在优化副本上 ffprobe packet 单次读（18GB=14.6s）缓存+`[AVSyncCheck]`；手动分段校正入口（主轨头右键）；已验证 map（14 洞/45,244ms）落用户缓存。②**识别后无字幕**：readiness gate fail/cancel 无 trace 无通知静默保留旧工程+autosave 代次误判"有编辑"；修=trace/芯片/挂起重试（下次进 Studio 自动重载）+undo 计数判定+交接保留 playhead/zoom/selection+`[StudioSubtitleRefresh]`。③**模型点击跳到第一行**：`selectedFirst` 改每生命周期一次（首次打开置顶），会话内稳定，`[ASRModelOrder]`。新测 10 项（含真实 MainWindow 交接端到端）+round40 更新+上轮 FLV 套件全绿（163 相关回归，1 失败=KI-35 既有）。叠加轨/导出链域映射未做（KNOWN_ISSUES）。见[完成计划](../../exec-plans/active/2026-09-17-avsync-subtitle-refresh-model-order.md)、[studio 架构 2026-09-17 II 节](../../architecture/studio.md)。

**2026-09-17 · FLV 无损优化副本与渐进波形落地（EXE 已重建入位默认包）**：媒体读取层两问题根治——①FLV 慢：`indexed_media.py` 升级为 MP4 优先（codec 门控）→ MKV fallback → 原文件的无损 remux 服务（`-c copy`，`-progress` 进度/可取消/页面关闭杀 ffmpeg，v2 缓存键+legacy seek-v1 复用），filmstrip 缩略图与波形解码全部换绑优化副本（mpv 预览第51轮已接）；②波形慢/不跟缩放：`waveform_cache.py` 改四段渐进（coarse 头 120s 秒级 → 优化副本上单进程采样整段 outline 轮廓 → 全量边解码边发布快照+追加式 LOD 金字塔 → 支持续算，与全量逐位一致），`choose_level` 加覆盖判断后加载中 zoom 永远即时重采样（不再等全量），LOADING 文案带百分比。dev 侧 32min 合成 FLV 验收：remux 1.0s/498MB/s packet 数一致、二次打开 0ms 命中、PyAV seek 38ms→1ms、coarse 146ms/全量 1.5s/暖开 1ms、五档 zoom 0.01–14ms、取消无残留 ffmpeg；offscreen 真绘制 partial 20% zoom 重绘 11.5ms、LOD 0↔6。新单测 12 项（含页面级端到端）+相关回归 183 过（1 失败=KI-35，HEAD 既有）。

**EXE**：正式 staged 流程重建入位 `dist/2ByteASR`（根启动器不变）。生产 `68a328f` / SourceSHA `4d06643778090692edcb0a2880552b0bee0f57c741a886aa880d5984b17aed9a`，642 输入，Build Truth 630 原文件/334 编译模块/1 spec/4 主题资源零差异（dirty=true 仅既有用户 README 修改）。EXE 12,602,659 bytes / SHA256 `5ab0597a061d979209f25d0617763d05f96c90042a5a916e39fda4fa2fad663d`；完整包 16,295 文件 / 1,624,350,296 字节。冻结验收三次（staged×2+默认路径×1，argv 开 12min FLV 工程+隔离环境）：包内 remux 0.53–0.58s、全量波形 1.42–1.47s、MEDIA_OPTIMIZE/WaveformLOD/WAVEFORM trace 落 `studio-open.log`、无残留 ffmpeg、优雅退出；冒烟运行写入包目录的两份运行期文件已清理回构建原貌。旧默认包 8cd1730 备份于 `dist-prev-8cd1730-prebuild`（16658 文件）。真机用户验收待反馈。见[完成计划](../../exec-plans/active/2026-09-17-flv-remux-waveform-progressive.md)、[studio 架构 2026-09-17 节](../../architecture/studio.md)、[packaging 2026-09-17 节](../../architecture/packaging.md)。

**2026-09-16 · 识别恢复与设计流程独立包交付，剩余验收保留**：`dist/recognition-design-20260916-r1/2ByteASR/2ByteASR.exe`，生产0108cca / SourceSHA464d95a79f8c2bbc9e4486820060b4d719fd90c6cd9963977726d4bd1251c690，640输入Build Truth零差异。最终EXE原任务1127 cue恢复、同路径缓存刷新、完成/需复核、正常编辑保存重开及原生播放通过，原工程hash保持；本地GPU真实首批在worker结束前可见。FireRed同素材默认batch1结果完全一致；batch2有文本差异，未提升默认。完整API性能/重叠按用户指示跳过。source-8技能由最终EXE两个普通短输入全新请求及定向重做实际加载；Gemini不再被负向前瞻schema拒绝，但后续503保留。Grok681秒返回的三稿技术失败；最终初音重做A“清透合拍”自视觉检查及49+7项应用保存重开导出通过，额外真实动态片段六秒180帧导出通过，用户满意待确认。普通短输入多稿审美仍未通过。有限6生成/0外部修复/2重做，282119已返回tokens，仅Grok已知0.0901884美元，其余未知。67/74/83/3定向测试通过（重叠不相加），继承stage9旧离线模拟契约自检失败如实保留。随包恢复工程、示例媒体/主题/成片、全部失败与并列图；默认包、用户配置/原工程/原README保持。见[活动计划与未完项](../../exec-plans/active/2026-09-16-recognition-delivery-and-design-workflow.md)、[取证与测量](2026-09-16-recognition-design/README.md)。

**2026-09-16 · 认可原作还原通过，新生成质量尚未稳定**：用户认可f0d618c2f2f3414ea77b9e7872c76856三稿外观。独立包`dist/reference-quality-20260916-r1/2ByteASR/2ByteASR.exe`生产a1d274e / SourceSHA906cfcf5b32ab987cc7d52db8bee7ef0ff816a13415d89ac4e7ae619e5695229，628输入/616原文件/329编译模块Build Truth零差异；三原作正常导入、卡片/完整动画、改字、应用保存、新进程重开和六秒导出通过，18点HTML/导入/生产像素差0，原稿保留。图一匹配3eeeb…，同r3包但DeepSeek非推理/300秒/简brief/无实际图片；认可稿Astra/900秒/具体多轮反馈/有图片。原A受控SVG纹理/data-block完整恢复，B/C不变；通用设计方法、推理预算和SVG绘制材质误判修复已进入生产。4生成/4模型修复、140082返回tokens、费用未知；后三轮完整9稿中7稿可渲染但全部视觉拒绝，2稿技术失败，目标B未完成，计划保持活动。最后source-7仅一次包内新生成，不能称三轮同版本稳定。额外鼠标拖动探针未取得有效选框，未标通过；程序化整体移动/缩放像素一致单独记录。保护功能回归通过，历史性能门保留；默认包/启动器、用户配置/工程和已有README修改保持，未push。见[完成计划](../../exec-plans/active/2026-09-16-reference-fidelity-generation-quality.md)、[完整取证与全部轮次](2026-09-16-reference-quality/README.md)。下文为历史快照。

**2026-09-16 17:24 · Minecraft本轮完成，r3独立验收包交付**：P0红石opacity伪冲突修正，全部动作保留；主题引导/完整动画卡片/整体重做、流式限额和显式截断恢复、定高文字区域长句适配均已验证。用户追加1次后最终7次生成/3次模型修复。最终r3新请求f0d618c2f2f3414ea77b9e7872c76856：Astra 461.484秒、32765 tokens、0修复，3/3技术及Astra连续视觉通过；A草土石路牌、B红石双活塞、C珍珠黑曜石门，全部432帧及无字/实际游戏静帧合成已看。B正常主题重试/应用保存46检查、新进程重开/实际导出7检查，六秒180帧221364字节通过；恢复稿C另46+7通过。最后57项恢复/修复、17项真实字体像素/换行、44项文字/材质/位置/动作回归通过，保护功能62项保持此前通过，未重跑全库。包 `dist/minecraft-acceptance-20260916-r3/2ByteASR/2ByteASR.exe`，生产35ecb31 / SourceSHA6def8c87327ca2948796a8cc266f138d13295359398bdd16712dc32991370813，625输入/327编译模块Build Truth差异0。作品入口为包旁`作品/index.html`，全新与恢复稿分开保留。总返回用量131320 tokens，费用未知。新生成仍慢且只有一次最终包成功样本，不宣称100%成功率；真人审美未确认、历史严格性能门保留。默认包/启动器、用户配置/工程与已有文档修改保留，不push。见[完成计划](../../exec-plans/completed/2026-09-16-minecraft-design-motion-conflicts.md)、[完整调用和取证](2026-09-16-minecraft-motion/README.md)。以下本轮过程快照及更早r5记录均为历史进度。

**2026-09-16 · r3冻结恢复闭环通过，追加新生成进行中**：独立 `dist/minecraft-acceptance-20260916-r3/2ByteASR/2ByteASR.exe` 已构建，35ecb31 / SourceSHA6def8c87327ca2948796a8cc266f138d13295359398bdd16712dc32991370813，625输入/327编译模块Build Truth差异0。包内恢复三稿各144帧与已评审像素一致；选C完成46项正常动画/重试/应用保存与7项新进程重开/实际导出，六秒180帧253807字节。用户明确追加一次生成，额度7/6，r3新请求f0d618c2f2f3414ea77b9e7872c76856进行中；不将已通过恢复流程冒充全新生成。

**2026-09-16 · 长句实际像素复核修正**：此前适配自动通过不足以证明完整，A/B长句在固定牌面上伸出/裁切。现共享浏览器排版仅对作者定高文本区域溢出做显示字号拟合，短句恢复原字号，源码/配置/动画不改；三稿长句、多行、50–500ms实渲染复核，17项字体/换行/LIVE与Remotion像素测试通过。r2构建后发现，最终独立包改为r3待构建。真实生成仍6/6、模型修复3/6，最后包全新生成额度限制保留。

**2026-09-16 · Minecraft作品与恢复闭环里程碑**：完整生成6/6、局部模型修复3/6。r1 EXE真实新生成遭SSE协议字节限额截断，保留失败；已分离32MiB协议/1Mi字符正文上限。A/B原始完整候选保留，正常恢复只补C缺失字段；C单位错误再以单独CSS事务纠正，全部动作保留。Astra已看三方向各144帧及真实游戏静帧合成，A草土石浮岛、B红石活塞可用，C黑曜石传送门运行明确但保持较克制；非真人审美认可。源码正常UI选B的动画播放、重试新实例、应用/保存、新进程重开和实际六秒180帧导出通过，57项最新相关测试通过。最终修正版r2待构建；最后包真实全新生成条件尚未满足，六次额度已用完，不将恢复算新生成。详见[本轮计划](../../exec-plans/completed/2026-09-16-minecraft-design-motion-conflicts.md)。

**2026-09-16 · Minecraft 动态设计重做进行中**：用户否定上轮 CRT 审美结果，本轮不沿用其视觉通过结论。已只读保存 8aa7 原件并在浏览器精确复现 500ms opacity 伪冲突：共享边界浮点误差 5.55e-17 秒。现 Python/共享 GSAP 按整数微秒和实际节点统一预检，保留全部作者动作；47 项相关测试与原稿 8 种时长、三实例隔离、倒退/随机 seek、失败清理及重试新实例通过。Minecraft brief 未被整段替换，但通用布局提示含无关纸角/币缘/CRT 例子，原稿本身已稀释主题。source-5已改为6秒作品优先，移除无关引导并加入完整动画/整体重做入口。真实生成5/6、局部修复2/6，尚无视觉合格稿；第5次Astra请求远端断开，最后一次留给独立EXE。补齐Responses SSE和两项契约误拒，47协议/契约、27身份/预算/重链接、62保护功能测试通过（非全库）。作品与最终EXE闭环仍在实施。见[完成计划](../../exec-plans/completed/2026-09-16-minecraft-design-motion-conflicts.md)、[ADR0039](../../adr/0039-motion-property-time-ownership.md)。下文 r5 仅是历史交付记录。

**2026-09-16 · AI字幕质量轮与r5独立验收包完成**：bc35已离线取证并纠正逐轨opacity、DOM同构和材质子串误判，独立错误聚合为严格局部事务，合法候选不因同伴失败丢失。修正Responses包装、失败卡片摘要及正文/装饰副本的内边距宽度。最终 `dist/user-acceptance-20260916-r5/2ByteASR/2ByteASR.exe`，0.2.0 / 生产`75399bc` / SourceSHA `efeb82ce9516259ab285b6056204fa5083ed87517f1d3e68c3da9d5596944401`；619输入、607原文件/322编译模块Build Truth零差异。最终EXE真实新请求 `f1ce7ee7f2b84707a15e76f834970d2b`：DeepSeek/deepseek-v4-pro 46.906秒、14316 tokens、0修复，55.015秒形成三稿18图；Astra选C，41项生成应用保存+7项新进程重开导出通过。3秒90帧实际H264 124,547 bytes，六帧worker/成片压缩差2.919–3.243，长句/两行/50–500ms实际图通过。12/12生成、6/6修复，总已返回用量90245 tokens，费用未知；无用量失败不按零计。5次DeepSeek新生成首次技术13/15、视觉采用3/15（均CRT），纸/金属仍不稳定，不宣称三稿全优。45核心、2Qt、7实际合成、13文件117保护功能回归及最终12像素测试通过，未重跑全库。历史严格播放/冷启动限制保留，默认包/启动器/Provider及用户README不动，不push。详见[完成计划](../../exec-plans/completed/2026-09-16-ai-design-quality-and-reliability.md)、[全量比较与证据](2026-09-16-ai-design-quality/README.md)及[ADR0038](../../adr/0038-composed-visibility-and-local-material-repair.md)。

**2026-09-16 · r3独立反馈修复包已交付，AI视觉质量未通过**：生产提交 `eff720b45085a9513c4cede30a12ee2fbb6342fe`，SourceSHA `b615b5c372bc6077c3c77d42999810b3da28a18bc24c4658b19b70ae37f4a757`；`dist/user-acceptance-20260916-r3/2ByteASR/2ByteASR.exe`。607构建输入、595原文件/317编译模块/1spec/4主题资源Build Truth零差异；24个相关测试文件按最新复测合计321 passed，未重跑全库。V/A职责、九行共用三列、离线片段右键真实文件框、原子片段/空组删除及撤销保存新进程重开，源码和最终EXE正常UI均通过27+4项；11组实际PCM、三/四字幕及4秒实际导出通过。当前175%与实际125%轨头图保留。最终EXE的新生成请求 `40930336a41d469db7a8b5cbf0d917c7` 使用原DeepSeek/deepseek-v4-pro、无旧稿/响应复用，64.984秒返回正文、75.172秒形成三稿15预览；Astra逐图审核全部拒绝（中文字阶梯、底板过重、金属横条切正文），未应用/保存主题/重开主题，**AI全闭环未过**。保留原文、预览、审核与首次失败；历史严格性能门原状态不变。默认启动器/默认包/r2/用户配置/已有README修改保持，不push。详见[本轮完成计划及限制](../../exec-plans/completed/2026-09-16-r3-user-feedback.md)和随包README。

**2026-09-16 · 用户故障修复独立验收包已交付**：生产提交 `39f5249e122446d75411c6a293dfa09529ddb89e`，SourceSHA `50c4b73be4eb3ed49764271492535a3a7d6a64b103c446c0d1dc2dacc2247e94`（604 输入）；`dist/user-acceptance-20260916-r2/2ByteASR/2ByteASR.exe`，Build Truth 592 原文件 / 315 编译模块 / 1 spec / 4 主题资源零差异。48 个相关测试文件 **390 passed / 0 failed / 0 errors / 0 skipped**，编译、发布卫生及构建输入一致检查通过；本轮未重跑全库套件。

最终包正常界面六项通过：三轨同时显示及增删四轨/撤销/seek/scrub/保存重开；逐片段脱机提醒、正常独立音频/字幕继续播放、文件框重链接及缺素材导出拒绝；默认混音、单/多 Solo、Mute、运行中失效恢复的 11 组实际消费 PCM；按钮/轨头/文字/片段 Delete；AI 真实响应继续、本人读图选 A、应用保存并新进程重开；三轨 4 秒成片的 100 帧完整解码与 440/660/880Hz 音频。最终 AI 操作 `20237f7f535a425ab935df542c843ed9` 复用本轮 DeepSeek/deepseek-v4-pro 真实响应，新增设计生成调用 0；B/C 视觉不合格保留并禁用。重开最初数秒为近似 LIVE 镜像，额外新进程等待 15 秒后 WGC 确认完整折纸 HTML 样式，不能以早期截图冒充样式一致。

**仍开放**：60fps/20条50ms cue中，静态有 1 空白帧、HTML 有 1 旧字帧；严格播放原阈值 20/33.4/50/4ms 的实测为 66.9498/104.3021/69.7692/9.5091ms，四项均失败。旧 HTML 基线缺失；本轮性能输入不同于旧基准，未作同输入性能比较、未重跑完整 1000 条矩阵。按用户明确要求提供独立人工验收包，不提升默认包。默认启动器、默认包、旧验收包、用户工程及原 README 修改保持。完成细节见[本轮计划](../../exec-plans/completed/2026-09-16-user-acceptance-failures.md)，限制继续由 KNOWN_ISSUES 与原活动计划跟踪；随包有 README、Build Truth 和逐文件 SHA 清单。清理构建缓存后最终EXE新PID14632正常重开三轨/无Solo通过；受保护5文件SHA保持，最终分发清单16,278文件/1,460,185,637字节。

以下带日期内容为先前里程碑；与本快照冲突时以上述实际源码/最终包证据为准。

**2026-09-15 · 独立验收包已按追加指令生成**：`dist/cli-acceptance-20260915/2ByteASR/2ByteASR.exe`，e632528 / SourceSHA `f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a`（597输入），与2753项完整回归的生产源码相同。Build Truth585原文件/309编译模块零差异；包内正常UI6批96条15.9秒、保存新进程重开通过，用户配置不变，新增模型调用0；字幕离线15门和清理构建目录后复验通过。ASR旧离线夹具缺coverage回执，源/包均出现3次模拟请求而断言期望2次，明确未计通过并录入KNOWN_ISSUES。默认包保持8cd1730；高级短cue/重叠/严格播放/AI旧门仍未过。包内身份、使用说明及清理回执见[打包计划](../../exec-plans/completed/2026-09-15-independent-acceptance-package.md)。

本次独立包16292文件/1641792312字节，无重解析链接，随包有SHA清单。追加tmp清理删除1280个生成缓存/本轮构建中间目录、1917文件/8936835985字节；tmp逻辑48641528718→39795288777字节（48.64→39.80GB），起止扫描错误0。旧37环境及用户数据/验收原件保留，默认入口与用户README哈希保持；本次独立打包/清理计划完成，原CLI未过项计划仍active。

**2026-09-15 · Windows 桌面工作流**：正式根 `2ByteASR.exe` 转交默认完整 `dist/2ByteASR`，本轮最终包8cd1730，SourceSHA `10e750e46b296a0f9546a30972d04d66cb06664ffb6d727430b26f0eb37bb110`，597构建输入/585原文件/309编译模块，Build Truth零差异。新增轻量CLI、现有single-instance多文件转交及统一异步媒体入口；23项相关测试通过。此包包含构建时其他并行任务代码，**不代表旧字幕/播放/AI严格门已通过**。默认旧包和启动器可从 `tmp/windows-file-workflow/default-backup/` 恢复。原生DOpus Everything Local/Global已验证范围；Listary动作配置已保存，实际菜单点击受桌面工具接口限制，计划仍active。详见 [Windows工作流](../../integrations/windows-file-workflow.md)、ADR0034和活动计划。

**2026-09-15 · 本轮字幕修复与默认包身份**：默认EXE现为上文另一任务的8cd1730。本轮对最终源码cfa30d4 / SourceSHA `f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a`（597输入）只读核对，309编译模块均相同，唯一原文件差异是最终更新的回归脚本 `scripts/run_test_suite.py`。当前默认包包含本轮生产修复，但不是最终源码完全同字节的字幕验收包，播放/AI门仍未通过。下文“默认旧包99df3e1”仅指报错/接手时。最终源码正常UI缓存重放17.0秒、6批/96条、保存新进程重开通过，新增模型调用0；一次完整314文件回归2753 passed/0 failed/0 errors/0 skipped，所有进程正常退出，编译/发布卫生/起止源码及测试指纹全部通过。用户已有README哈希不变。详见[精简交接](2026-09-15-cli-terminology/README.md)。

**2026-09-15 验收更新，完整回归已过、构建门未满足**：60fps/20条50ms身份夹具，HTML零失败，高级静态仍1帧不符；100ms重叠三路均未满足完整可读cue集合（native同作者位置叠字，高级单cue所有权）。严格light双轨动画224cue全部采样，四门为边界P99 38.3562 / 移动max45.1652 / 心跳max33.2225 / P95差12.2072ms，仅心跳过，阈值未变。新离线源帧像素匹配不依赖条码/Clock：无条码正常UI播放139采样中131得到实际解码PTS、8不确定；不确定帧不伪造时间，不声称原生mpv PTS或物理扫描已通。像素/PTS7项、真实环境损坏19项通过；后者每轮只复用main/moss两个新槽，旧37环境不动。详见[当前计划](../../exec-plans/active/2026-09-15-cli-terminology-polish.md)。

**2026-09-15 更新：已复现的非重叠原生双说话人重影已关闭**。后台预取对带测量字段的快照误判高级路由，额外向mpv发布第二份字；现与前景仲裁共用原始recipe路由。相同24fps合成工程589个WGC帧，边界/连续/seek/scrub全部通过，原失败17/60降为0/0。普通/高级预取6项回归通过。AI三稿正常UI另真实调用Grok一次，原300秒预算内只有思考、正文0，未进入预览/应用，费用未知；名称补全也已扣除主请求已用预算。P0缓存UI同提交重放与新进程重开通过（新增调用0）；真实Grok累计22次，已知费用$0.56424048，另2次未知。高级首帧/重叠及严格四门仍未关闭，最终完整回归已通过，未构建本轮新包。

**2026-09-15 · Grok词库/校对正常UI闭环通过**：失败任务来自当时默认旧包99df3e1/Grok4.6，旧字符守卫与CreateProcess argv上限两种根因。真实33636字符首中尾标记完整返回；合成25800字符/34435UTF16 argv原生复现CreateProcess WinError206，当前共享文件传输不再把正文塞入参数。正常UI的13已核验词/80候选/96条合成证据，经6批真实搜索全部检查；6外批/12实际校对子请求全部成功，完整checked_ids回执、正文/speaker/时序/保存新进程重开通过。首轮术语预算失败原件保留，修重复上下文后复用6个成功校对缓存、0重复校对请求。P0合计21次真实Grok（18 UI+3探针），已知$0.56424048，另1次费用未知；正常AI生成另1次，与P0分账。最终314文件全量2753通过；当前默认EXE版本见本页顶部核对。见[本轮计划](../../exec-plans/active/2026-09-15-cli-terminology-polish.md)。

**2026-09-15 存储收尾**：同口径tmp逻辑字节42,698,806,998→48,641,523,369（42.70→48.64GB），706786普通文件/6237重解析点跳过/0扫描错误。仅清理本轮12新环境、73隔离生成缓存目录及33份有保留原件且SHA相同的字体副本，累计265610文件/7,674,053,714字节；本轮保留2,329,892,266字节验收证据与测试输入。全局增量包含另一任务构建和备份，不能全部归因本轮。旧37环境、用户数据/配置、唯一输入与原始失败保持；用户README哈希不变，默认启动器/EXE变更归属上文另一任务。旧HTML同SHA已知副本未找到，基线缺失无法复验。清单和快照见精简交接。

**2026-09-12 · 存储/字幕交界/CLI本轮收尾，未达到新包条件**：生产源码冻结于`9cc8544`，SourceSHA `93ca5591bc92d82eeeaea492459093ad1f76516279a53e3e85fcfc9084797f8b`（590输入）。完整309文件主跑为2699 passed/0 failed/0 JUnit errors/1 skipped，另1文件进程崩溃；缺失拼接媒体改为自生成实际视频，诊断测试持有QApplication到清理结束，两完整文件复测15 passed。按文件最新结果合并覆盖2702 passed/0 failed/0 errors/0 skipped，明确来自主跑+补测两轮，编译与发布卫生通过。[完整原始结果](2026-09-12-storage-boundary-cli/evidence/regression/summary.json)、[最新逐文件覆盖](2026-09-12-storage-boundary-cli/evidence/regression/current-test-coverage.json)。

已通过：df50官方文件输入argv44358→10671；cfd/fbbc三次DeepSeek技术重放；180px长句/显式换行三路四DPI512门；单说话人native1000条；三路1ms间隙短导出各13边界帧；P6.2 22门；三路57.55秒导出各3453帧完整解码/PTS/音频/20句正文；真实取消932.554ms/27门。

未关闭：高级1000条静态27/HTML39个旧cue采样、双轨重叠单cue；双说话人native在mpv内部播放图中有重影而暂停正常；严格light播放四门仅心跳通过（43.3909/50.1382/36.9174/13.1607ms）。通用mpv视频帧PTS未取得；旧HTML原视频已在清理中删除，保留SHA/历史68点，无法再按原文件重验。Grok三轮/4次CLI无合格三稿，未进入15帧/应用保存重开，不再外发、不构建。

初轮tmp释放77,967,066,552分配字节，103,551,725,944→25,774,365,632；收尾又删除37,585文件/10,938,347,056分配字节，4,146个占用文件跳过；最终tmp为44,022,965,312分配字节（44.02GB），扫描错误0。37个新测试venv约14.80GB按原禁删指令保留，额外删除询问尚未收到授权；本轮其余保留为证据/成片与占用文件。启动器/已有EXE/用户报告/cfd及fbbc原稿六项hash和生产SourceSHA全部保持。[本轮交接](2026-09-12-storage-boundary-cli/README.md) / [完成计划](../../exec-plans/active/2026-09-12-storage-cue-boundary-cli-budget.md)。

以下为较早阶段快照，当前任务判断以上述实测与活动计划为准。

**2026-09-12 · MotionSpec修复/真实选框独立包已交付，AI闭环仍开放**：新完整包 `dist/motion-selection-20260912-r1/2ByteASR/2ByteASR.exe`，构建6333101 / SourceSHA `0908e32bc15144b0e3f7e6009305a6a373283fa94b0699a1f54fa3e1319eacae`。575输入/563原文件/296编译模块/4资源Build Truth零差异，完整16,270文件/1,769,279,149bytes；根默认启动器、旧包及用户README修改SHA保持，不push。

validator白名单一次同Provider数字patch/严格diff/完整重验/代际取消receipt已实现；合成真实DeepSeek父c1564f73/repair3198d5f1仅rotationY121→80通过。历史两原稿存在，只改获准数字后仍有其他契约错误，外发历史修复被自动审批拒绝、未执行。正常UI三次87a3399c/70a3d711/9ece6688分别因DOM同构、字符串MotionSpec、data URI安全门失败，上限已用完，15帧/选择/应用/保存/新进程重开未过；新EXE未独立外发repair。

选框改读实际libass/高级display raster/HTML同页主体alpha，4逻辑像素padding；修正mpv字体回退、未选择handles和拖动提升/多行匹配。源码四DPI96组2048门、EXE代表12组256门、源/包全屏装饰各18门通过，本人直接看图。超长单行越画布、多行被规范化等原排版限制保留。源/包P6.2各22门、取消各27门（513.389/398.475ms）；新EXE三路导出11.474/28.194/107.129秒，各3453帧/1080p60/全PTS网格/音频SHA/三尾帧/20cue像素通过，文件与源码一致，普通/静态相对旧包+1.10%/−4.08%。聚焦200过4旧败；正规入口232过5旧败后停止，卫生旧问题保留。离线自检源/新旧包同12过1败（2343.06>1814px）。严格播放/实际mpv PTS/旧HTML像素等价未扩张修复。[十项交接](2026-09-12-motion-selection/README.md)、[完成计划](../../exec-plans/active/2026-09-12-motion-repair-selection-bounds.md)保持开放。

**2026-09-12 · 名称/播放头/完成页独立包已构建验收，严格门仍开放**：新完整包 `dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe`，9683056 / SourceSHA `be435c60a9d3b5ae9c7c637956629c71bc21a271e02a3ef61d58bba21c483bdd`，570输入/558原文件/293编译模块/4资源Build Truth零差异。指定AI请求三稿本有name，旧适配器误验WebTheme包装；统一输入、一次元数据repair、安全fallback、完整验证和原子保存已实现，相关作者契约121项通过（非正常UI闭环）。源码六次真实生成均被技术/三稿门拒绝；最终包第七次661b三稿及15张实际预览技术通过，视觉reject_all，未应用/保存/新进程重开，碎笔画精确光栅原因仍待定位。

完成页底线对齐、全宽60px主操作、统一次操作、真实码率/monotonic receipt，源码和新包125/150/200%DPI宽中窄各62门通过。新包普通/静态/HTML导出11.349/29.393/112.387s，比r6 −2.33%/+2.75%/+1.62%，普通/静态≤10%门通过；三路与源码/r6字节相同，独立完整解码各3453帧/1080p60/逐帧PTS网格/音频/三尾帧通过。P6.2源/包各22门、正常取消各27门通过（442.567/491.101ms），旧成片副本与进程树清理通过。根回归20文件101通过/2旧基线同样失败，另AI面板和静态旧测试桩失败保留。

播放保留唯一Clock、异步局部cursor和有界gen2推迟，纯静态无tracks/后处理才跳过重复分层。实际六条件均覆盖，但源/包严格性能仍未全过；源码静态详细修后最大198.957ms，包静态167.554ms。正确源码1000段/2000cue light测P99/max43.127/63.324ms、心跳43.263ms；最终包同覆盖detailed测39.482/108.781ms、心跳86.122ms，四项严格门均失败，探针模式不同不能直接算性能退化率。同次108.781ms最差窗实际含GUI Gen2 61.647ms：私有内存增长135,507,968bytes触发128MiB策略恢复后产生；audio_graph genexpr只是触发时栈，不能把约74ms compositor/apply全算音频图计算。同包同夹具light对照P99/max41.880/76.341ms、心跳59.507ms，四门亦失败；其70,782,976bytes增长未触发GC恢复，最差窗仅0.240ms Gen0，不能归因Gen2。详细探针对内存和时序有开销，具体native锁/GIL闭因未证明。最新视觉拒绝A性能夹具亦未过，不是正常主题应用成功。暂停/seek意图保持，但实际视频PTS均缺失；新包HTML反馈18.851ms、心跳50.686ms未过。默认入口、用户工程配置、旧交付及用户修改的上轮README保留，未push；[本轮交付与逐项限制](2026-09-12-name-playhead-receipt/README.md)，[完成计划](../../exec-plans/active/2026-09-12-name-playhead-receipt.md)不关闭。

**2026-09-12 · CLI / 播放头 / HTML与完成页交付，性能及严格像素门仍开放**：最终独立完整包`dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe`，22dce5c / SourceSHA`f8eab2f40831e90c2d3e54aa5c7ddd19d8a74222698efe594b8e9844b342e274`，557输入/284编译模块零差异。包内真实Codex 11.194s成功；普通ASS 11.620s、静态高级 28.606s、HTML冷 110.590s（源码热18.189s），3453帧/1080p60/57.55s、三尾帧及音频SHA一致。完成页封面/真实字段、DPR1.25/1.5/2.0及键盘/错误反馈通过。151项Python回归、CSS作者七时长保持/退场检查通过；CSS/GSAP浏览器MAE最大1.150/0.475，反向0.031/0。r5提前退场已修并撤销旧HTML视觉通过判定；旧片入场相位仍有差，严格视觉等价未全通过。

冻结112边界handler P95原生2.897ms/双轨HTML8.112ms；paint最大49.736/66.212ms，原用户200ms未复现。暂停单点P95原生49.617ms/HTML53.154ms；HTML鼠标反馈max45.959ms，播放单点P9571.459ms，新AI夹具非边界GUI心跳112.112ms；一帧/8ms/50ms严格门未全通过。本机mpv不提供视频帧PTS，Clock落点不是视频PTS证明。多轨22/22项通过；隐藏V1及trim/移动完整headed矩阵未全补齐。HTML90秒、临时PNG全局2GiB、原200ms现象继续开放。默认启动器未替换；[完整交付证据](2026-09-12-cli-playhead-html/README.md)、[完成计划](../../exec-plans/active/2026-09-11-cli-playhead-html-export.md)。

**2026-09-11 · 预设/压制回归已交付验证过的修复，仍有未决项**：最终实现c482ab2，独立包`dist/preset-export-release-20260911/2ByteASR/2ByteASR.exe`。冻结普通12.121s、原内容静态高级31.373s、HTML228.746s；全部3453帧/1920×1080/60fps/57.55s，完整解码、三尾帧、音频decoded SHA一致，三份各20cue保持段有烧录像素；548构建输入/277编译模块零差异。定向126项通过，扩展旧套件仍有失败。默认入口仍99df3e1。[完整证据与限制](2026-09-11-preset-export/README.md)。

根因：57517ms合法帧被旧合成器因decode-ahead EOF拒绝，READY是错误兜底；预设recipe被旧控件重建，Heavy字重在400/500间退化；独立FFmpeg未获得Qt注册字体，ASS REAL_DIM与CSS em单位不等。现真实Heavy900、作者90px、15字墨迹1345px一致；明确字段覆盖/几何显式选择/不缩字拆cue/保存重开通过。最后发现HTML零尺寸根容器导致全透明，修复舞台与二次缩放并新增像素预检；旧205.11秒结果已撤销成功判定。源码基准无字幕11.88s、普通11.69s、静态高级29.17s（冷40.10s）、完整HTML221.48s，后者91.5%在逐帧浏览器。**现有副本未复现七字换行**，严格P95/独占GPU遥测及预览worker重启专项等仍未全测，保留[完成计划](../../exec-plans/active/2026-09-11-preset-export-regressions.md)。

**2026-09-11 · 根目录默认 EXE 已切换到三物件动效新包**：用户明确要求将独立新包设为常用入口。`2ByteASR.exe` 现通过当前源码重新编译的启动器打开 `dist/2ByteASR/2ByteASR.exe`；默认包为 99df3e1 / SourceSHA `6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e`，与 `dist/caption-object-motion-20260911/2ByteASR` 的 16,225 文件逐文件 SHA256 一致。默认路径 Build Truth 536 输入 / 524 原文件 / 269 模块 / 4 字体资源零差异；从根入口启动离线 13 门 / 0 请求及真实 Studio A/B/C 导入、各 3.157 秒静音短播全部通过，包内身份和资源路径均为默认目录。旧默认包及旧启动器保存在 `tmp/default-exe-20260911/`，独立新包仍保留；未改用户配置或工程。见[默认入口切换计划](../../exec-plans/completed/2026-09-11-promote-default-exe.md)。

**2026-09-11 · 三物件动效重制完成工程验收，待用户审美反馈**：纸牌抽翻与510ms印墨、金币上下模压合与非周期分层反光、实体CRT分区锁定与编码帧可见余辉分别重制；$实测偏差(−0.5,0)px、LUCKY净距13px。修复强制六装饰类导致模板化、小字对比度及C关机压缩玻璃残留。共享runtime和用户数据契约未改。59项回归、A50/B52/C50六时长实屏、各21生产runtime、3秒90帧真实编码/六解码帧、完整HF通过（B淡出两条warning保留）；源码与新包各三稿真实导入APPLIED静音短播通过，C位置保存重开14门/生产bbox一致。旧→新平均帧处理耗时变化A−0.3%、B+2.4%、C−6.9%，未见明显退化，已有LIVE约16fps仍保留。新包`dist/caption-object-motion-20260911/2ByteASR/2ByteASR.exe`，99df3e1，SourceSHA=`6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e`；536输入/524原文件/269模块/4字体资产一致，离线13门0请求。新Provider创作未请求，没有本地文件外传。见[完成计划](../../exec-plans/completed/2026-09-11-object-specific-caption-motion.md)、[三稿/源文件/参数/全部验证命令](../../../examples/web-themes/balatro-object-motion-20260911/README.md)。旧cue边界性能计划继续保留。

**2026-09-11 · AI字幕材质返修已实现并完成本轮工程验收，审美待用户反馈**：A翻牌印字/B金币压印/C实体显像管重作，Cubic 11实际生效，字内持续纹理与主题语义出入场；新请求带本轮负评和本机/打包字体，有限循环/steps兼容旧MotionSpec。修复CSS数字字体名导致回退、真实档案校验误把隐藏残影当正文并漏认GSAP。25项定向与36项兼容回归、tsc通过；三稿各21实际runtime门、3秒90帧ProRes与六解码帧对照、完整HyperFrames布局/动作/对比度通过；源码和冻结三稿真实导入APPLIED各3.157秒静音短播通过，C位置/保存重开14门和生产导出bbox完全相同。唯一新包`dist/caption-material-20260911/2ByteASR/2ByteASR.exe`，bf6173f，SourceSHA=`0a665e3632ba74db3f86f269629c0bcb128a89e02cf64c946b1d5fdea5cf884e`，535输入/523原文件/269模块含Cubic字节一致，离线13门0请求。LIVE仍约16fps；新Provider创作未实际请求；Agy外发被审批拒绝，采用助手直接读图。新包后仅交付示例/文档改动。见[完成计划](../../exec-plans/completed/2026-09-11-caption-material-motion.md)、[三稿与使用方法](../../../examples/web-themes/balatro-material-20260911/README.md)。旧cue边界性能未决项继续在原plan保留。

**2026-09-11 13:34 · 唯一Balatro包与三稿交付，未关闭项明确保留**：新包`dist/caption-balatro-20260911/2ByteASR/2ByteASR.exe`，运行22f1787，SourceSHA=`7debc6d6c7609270ceffc2e44acd8489badac844eaa5dc7ef64705092208c9fe`；528输入/516原文件/268模块一致，冻结离线13门0请求。冻结双轨Web短工程32起点7.65秒，边界P95 7.29/max7.75ms，实际WGC30边界/381普通帧间隔P95/max16.667ms；播放不改selected，人工编辑通过。用户原工程200ms整幅冻结未复现，非边界GUI长尾和Web首帧迟到保留。三份自由DOM Balatro候选实际源码生产3秒视频、六解码帧、冻结Studio各3.157秒静音短播通过；LIVE约16fps，不冒充30fps。恰好三稿、内部主题评分8.2/8.8/8.2，未用户认可/未应用。HyperFrames完整layout check未通过，自动视觉审核服务与独立两轮创意交互未完成，真实新Provider端到端未验证。详见[九项交付记录](../../exec-plans/active/2026-09-11-cue-boundary-balatro.md)、[候选与实录](../../../examples/web-themes/balatro-20260911/README.md)。唯一构建后仅改交付示例与文档，无第二次构建。

**2026-09-11 13:02 · Balatro自由创意链源码/生产帧门通过，Studio与冻结验收进行中**：所有新请求保留原始prompt/hash与参考内容hash，接收三份独立作者DOM/CSS/MotionSpec，安全适配不改构图、不补旧本地稿；VISUAL_REVIEW把实际看图记录绑定源码及预览hash，默认不自动应用。旧三稿全部用户3/10负例，明确认可的旧Balatro参考独立记录。三稿一次集中修订后内部主题评分8.2/8.8/8.2，非用户认可；3秒真实ProRes六解码帧与LIVE MAE均<0.50，三个短长句/逐帧/hard-end检查通过。修正长句三层文字裁切及3D共面描边争用。26项机制/动作/旧恢复测试、2项真实面板测试通过。Agy图片外发被自动审批拒绝、未执行，当前助手直接看图；imagegen一次404。HyperFrames lint/runtime/61动作采样通过，通用layout仍有描边遮挡误报，完整check未绿。见[完成计划](../../exec-plans/active/2026-09-11-cue-boundary-balatro.md)、[ADR-0026](../../adr/0026-authored-caption-source-and-pixel-ledger.md)。

**2026-09-11 12:06 · cue边界源码门通过，Balatro创意架构待实施**：确认用户指定旧包0c71324/SourceSHA a06fb479…e0；短工程未原样复现其200ms整幅视频冻结。拆分active/selected、后台当前+2快照与预建DOM、单页面跨cue与首帧后台解码；八组原生面板/轨道矩阵各32起点7.65s全部通过，P95 3.43–6.16ms，最大20.87ms；最终Web双轨+旧验证元数据P95 6.98ms/max7.17ms、编辑选中保持。单页面31节点命中，边界0正式selection/scroll/inspector/ASS/save/seek/GUI解码；实际WGC30边界16.67ms、无周期200ms，浏览器抓帧延迟及非边界GUI长尾仍单独保留。round14应用按钮失败/未绑定draft.root teardown在入口HEAD重放同样失败；异步预备测试已修正等待。尚未构建，P1三稿当前全部按用户3/10负例处理，未展示新候选。见[完成计划](../../exec-plans/active/2026-09-11-cue-boundary-balatro.md)、[ADR-0025](../../adr/0025-passive-cue-and-prepared-playback.md)。

**2026-09-11 01:04 · 唯一新包通过定向运行，仍有未通过项**：功能提交2542b74/0c71324；`dist/caption-runtime-20260911/2ByteASR/2ByteASR.exe`，12,209,059 bytes，SHA256=`57a312aced2bff2b1f9c7d8f89802d25f4457faf0ced74da7f9105dd44c2d800`；进程内0c71324，SourceSHA=`a06fb479b4098d21c60a71c10e442f8196fc18d3ef9a3cc7e2c0eb0a62a868e0`。519输入/507原文件/264编译模块差异0、离线8门/0请求；新EXE五预设各5秒静音31状态单行/重开通过，编辑Enter30/30、median5.296/P956.765ms、键内0整表/ASS重建。三静态稿随包附带、用户未选、无需image_gen。DeepSeek最后复核为1应用调用但2设计HTTP（SSE→整段回退），另readiness1；严格一次底层请求未过。P0分阶段性能/视频预取/ASS增量、同像素Provider输入、三稿多样性和两稿Studio/导出等仍开放，不能称全部完成。详见本轮active plan末尾十项证据。

**2026-09-11 · 受控Provider静态试稿与偏好回读，构建前检查**：四个具名Provider在用户直接确认后各发出一次实际设计请求；Codex默认CLI20.42s、Grok4.6 80.42s、Agy32.91s可渲染。DeepSeekV4 Pro41.63s返回JSON/schema，但测试器先将暗渐变审美门混入schema、未保留HTTP正文，不能评分；Grok从原流日志恢复，未重发。Agy初次超长载荷只在本地失败、后一次实际请求用同图路径；模型明确未用工具看图，像素同输入未通过。三原稿均票根，仅Grok第一名做一次开放托底改进；最终三稿各浏览器技术门通过，审美分来自本助手读图、用户未评分。第一名另经Studio14门与3秒生产导出bbox完全一致；其余两份只验静态浏览器。新正常静态入口已为DesignSpec+确定性编译器，偏好文件新进程8门回读通过，3个pending候选/0用户选择。计划与三稿在本轮active plan及examples/web-themes/provider-static-20260911。未调用image_gen，未覆盖正式主题；仍有P0预取/分阶段性能及同构视觉等未通过项。

**2026-09-10 23:45 · 字幕运行时/仲裁/Enter 源验证，Provider试稿待续**：入口9793a83、无运行用户EXE；独立冷启旧包进程内c082108/SourceSHA eaa7c402…d2ce2f、31门。发现DTO遗漏preset身份/版本、ASS未完整消费解析外观、VisualGraph容器收窄换行、Web字体ready早于目标字体请求。已统一不可变解析/单行测量、最小字号数据拆cue与目标字体锁定。五预设180px长句各5.03秒静音、31状态含真实重开单行通过；3秒生产导出同hash/1行；共享Web21门含六生产帧通过。图二片段共识与人工保护回归通过。编辑器普通Enter原不前进，修后30/30正确、median5.21/P956.87ms、按键内0列表/ASS重建；普通确认2.09/3.01ms。旧Qt退出和round19夹具失败保留，未构建，下一视频帧额外预取未实现。见[完成计划](../../exec-plans/active/2026-09-10-caption-runtime-consensus-provider-trials.md)、ADR-0023。

**2026-09-10 22:20 · 四回归修复与无角色V3静态稿交付**：运行源码6846a06/f9cf641/c082108，入口HEAD曾为c8bfcf6；开始时无运行中的Studio，未冒用旧包身份。删除启动孤立键盘按钮，3次冷启各31门仅主窗口；管理表按FontMetrics/QSS padding动态测量，175%/100%/150%有效78/79/79门。缩略图改毫秒LOD/真实PTS/粗细渐进，31.8–35.6秒250ms细采样15个PTS正确，14视口门通过；指定交接34130→34033ms，数据重叠97→0，原生sub-text/Undo/生产自动保存/SRT/ASS25門通过；较长未验证交叉4组仍review。唯一新包`dist/studio-four-regressions-20260910/2ByteASR/2ByteASR.exe`，运行c082108，12,177,582字节，SHA256=`b3fe309956570d2348f437f94900fe5c4ff1bb61b1760f7d28f7a514ad351bde`，SourceSHA=`eaa7c40211a0762b63ecc9c3b090332736e16e6db3831e60552511c321d2ce2f`；509输入/497原文件/259归档一致，包内187正常入口门与0请求自检通过。用户取消熊硬门后已生成冰川舱窗/雪脊切面/霜印票根三份静态HTML、全图/1:1与评分，12浏览器帧/透明安全区/字体检查、32相关测试通过；不调用图像失败路由、不自动选稿、不改正式主题、不动画。详见[完成计划与八项报告](../../exec-plans/completed/2026-09-10-studio-four-regressions-static-v3.md)。

**2026-09-10 20:02 · A完成，V3在透明资产门阻塞**：A唯一包与32项真实S03应用、源码/冻结各183项正常入口、Build Truth及Stage9零请求证据见下段及[本轮计划](../../exec-plans/active/2026-09-10-confirmed-speakers-shortcuts-static-v3.md)。B内置imagegen唯一调用HTTP404，无输出；仓库无合格透明北极熊滑雪镜，未使用SVG/emoji/白块替代。V3新增15项视觉字段/静态颜色图层消费/资产身份Alpha门/逐项视觉拒收门与显式静态编译入口，17新+15既有测试通过；三份设计计划在`examples/web-themes/polar-static-v3/`，并非英雄帧。实际rendered_options=0、checked=0、未选择：三稿/裁切/contact sheet/多背景视觉门均未完成，不能称STATIC OPTIONS READY。未写动画、未渲染视频、未请求Grok、未第二次构建；源码B契约不在a037af4阶段A包中。计划保持active，待合格资产。

**2026-09-10 19:39 · 已确认双主播阶段A验收完成，进入V3静态稿**：816a91f/a037af4修复S06未确认阻断S03应用、独立显示编号、60%自动候选跨度、代表片段与斑马纹、仅可见点吸附、工具区内嵌快捷键。真实工程同窗口1轨32cue→2轨49cue，raw S02→显示S01/raw S03→显示S02；32窗口门及保存重开/SRT/Undo通过，原数据哈希不变。源码/唯一冻结包正常入口各183项、100%/150%鼠标77/79项、定向回归均通过。有效截图均断言Studio HWND归属；第一次被Premiere遮挡的截图明确作废。唯一新包`dist/confirmed-speakers-20260910/2ByteASR/2ByteASR.exe`，运行a037af4，12,158,938字节，SHA256=`23f1f78fd84164f7d66dd42cd790637da3f032ce57d84f43a68fc842d088c21a`，89.839秒构建；505输入/493原文件/258归档模块Build Truth差异0，Stage9包内自检0真实请求。B从19:39起限60分钟，仅三份静态候选，不动画、不再构建。[计划及完整交付证据](../../exec-plans/active/2026-09-10-confirmed-speakers-shortcuts-static-v3.md)。

**2026-09-10 19:22 · 用户确认S03后的修复进行中**：用户明确原始S03为第二主播，旧“身份未认定”结论不再适用。应用失败直接断点是`rebuild_selected_speakers`因S06待确认在cue创建前抛错；已改为人工标签最终优先、未确认候选单独提示。真实下拉/应用当前工程1轨32cue→2轨49cue（原始S02=32/S03=17），独立显示映射S02→S01/S03→S02；保存/重开/Undo/Redo/SRT/原缓存哈希32门通过，证据`tmp/confirmed-speakers/headed-r3`。自动时间跨度常量`MOSS_HOST_MIN_SPAN_RATIO=.60`，与声纹无关。快捷键内嵌/可见吸附尚在验证，未构建，未进入AI字幕B阶段。见[当前计划](../../exec-plans/active/2026-09-10-confirmed-speakers-shortcuts-static-v3.md)。

**2026-09-10 · 说话人/时间轴/入口/L限时收口，未全部验收**：当前实现589e53b、9aa0680、c5f1470、90ae0de；AUTO保持0，完整MOSS70段6标签随工程保留，现有管理提供试听/人工选择/离线恢复。原工程32cue/1轨，第二位真人未认定；S03/S06分别模拟可恢复2轨。Stage9/配置102、相关功能36通过，100/125/150%实际DPR各75鼠标门通过。源/冻结先前各105正常入口门通过，随后读冻结截图发现窄工具栏按钮重叠，90ae0de已在源码修正为96×38并验证相邻边界，**唯一包不含最后修正**。最后源附带完整复验有一次V2连按L后重播在2秒门内仍缓冲，UI/视频/音频均已1×；保留失败，不修改音视频性能。独立包`dist/speaker-recovery-20260910/2ByteASR/2ByteASR.exe`为c5f1470、12,148,116字节、SHA256=`2ae26d5384d802599a4f809dab8e857ff2d2dcd0335c36a73e95bec416de2191`，仅一次200.493秒构建；对c5f1470的Build Truth为504输入/492原文件/258归档模块差异0，Stage9包内自检0真实请求通过。此包为带已知顶部缺陷的测试包，不能称最终版；遵守一次构建上限未重建。原工程/缓存JSON及旧Stage9 EXE未变。原“10对”清单无法在当前单轨工程对应，保持未核实。[本轮活动计划](../../exec-plans/active/2026-09-10-speaker-recovery-timeline-transport.md)保留未关闭门。停止，等待用户验证；不继续AI主题。

**2026-09-10 · Stage9 ProviderSnapshot实现验收**：本轮仅修ASR配置/传输/诊断/缓存。Stage8/9及预检共用active profile不可变快照，显式CLI才可启动CLI，queue与request预算分离；grouped完整身份版本化，仅逐字符与边界验证AI结果缓存，旧文件保留。99项定向回归通过，既有accuracy_consensus两项本地fallback失败保留。实际DeepSeek V4 Pro最长102字2.109s/1请求，唯一7批场景13.140s/7次HTTP 200/0fallback，随后7/7cache hit、0请求/0.437s；输入全文逐字符一致，未跑Stage1–8。用户应用配置与源码目录配置不同，真实测试显式只读LOCALAPPDATA的DeepSeek配置。独立包`dist/stage9-provider-snapshot-20260910/2ByteASR/2ByteASR.exe`（20c1b9e，12,127,222字节，SHA256=e7b3e5bf95fb384ce9518a7d720fefc7664f1d100460ba5f57db1b8ac2ca9026）已完成一次构建；包内无网络自检exit0，499输入/487原文件/255归档模块Build Truth差异0。尚未真人验证；主题/重叠/拖拽/吸附未实施。首次旧兼容测试有网络隔离证据缺口，已封网修正复测，详情见[完成计划](../../exec-plans/completed/2026-09-10-stage9-provider-snapshot.md)。

**2026-09-10 本轮源码验收结果**：已提交缩略图106a833、真实V2播放优化fb06f06、DESIGN/英雄帧/共用GSAP运行时493ca26。第三轮“雪坡探看”样例已完成实际浏览器浅/深/游戏与关键帧复核；22项runtime/6张真实MOV帧/15项Studio位置与保存重开/生产后端3秒成片对照通过，76项相关回归与tsc通过，2byteskill最终校验通过。透明MOV20,434,039字节，主题档案和完整证据在tmp/progressive-v2-theme；用户审美认可仍未取得。**新EXE未构建**：真实V2 4×27.82→32.52fps虽明显改善，帧间隔P95仍66.67ms、P99 166.17ms，逐秒节奏门未完全通过。另亲眼发现原生橙色编辑框仍使用Qt文字代理边界，未贴合Web主题实际图形；拖动/保存/导出位置一致，但不能称编辑框几何正确。计划保持active，未假称全部完成。

**2026-09-10 13:38 · 共享主题运行时已验证，视觉与播放门仍未关闭**：新生成已改为 DESIGN → 三份真实静态 HTML 英雄帧 → 选择 → 结构化 MotionSpec，共用 paused GSAP 3.15.0；旧 CSS 主题继续兼容。新 runtime 20 项实采验证通过（正反 seek、延迟 FROM 初态、短 cue 阅读、硬清场、六张生产 Remotion 帧）；实际 90 帧透明 MOV 六帧对照通过，真实 Studio 拖动/播放/seek/重开 15 项通过，保存工程走生产后端导出的位置包围框完全一致。76 项相关回归及 TypeScript 检查通过。实际浅色浏览器复核发现正文过淡、熊轮廓仍弱，第三轮 Grok 定向修订进行中，不能报视觉全部通过。后续升优先级、30Hz限流、GIL调整、停字幕预取均无足够收益，已撤回。帧间隔均匀性未完全达标，**未构建新 EXE**。新增 2byteskill 为用户授权整理，非历史原件。

**本轮播放优化进度 · 2026-09-10 12:48**：真实V2原片20秒WGC原始画面更新由27.82→32.52fps，间隔P90由50→33.33ms，P95由100→66.67ms；仍有逐秒不均匀，不能声称全段稳定30fps。改为真实探帧NVDEC/CPU回退、复用转换器、仅转换选中帧、原生字幕后台独立发布，以及单个无变换V2由mpv GPU直接缩放。seek同generation旧decode epoch漏洞已补；最新play/seek首当前原生上传71/106ms。原素材约130–136秒近静止，最长重复包含源画面静止，原始指标保留。新主题及导出/冻结仍在验收，未构建新包。完整短测与未通过项见本轮active plan。

**2026-09-10 真人否决后重新验收（进行中）**：r2 的自动审美7–9分作废；真人报告缩略图冷加载慢、V2长期空白、真实4×仍不跟手、主题构图俗气。新计划见[渐进缩略图/V2/单一主题运行时](../../exec-plans/active/2026-09-10-progressive-filmstrip-v2-theme-runtime.md)。缩略图首个里程碑已做真实工程副本的15秒Qt时间轴验证：已就绪UI打开冷媒体V1/V2首83/123ms，整体50/80/100%=574/882/1057ms；热缓存159ms全显。44可见格仅44个前台请求，持久解码器2个，V1/V2轮询；快速pan/zoom另测冷首105/154ms、100%=1511ms，播放暂停期间解码计数不增长（交互细节见计划）。隔离Qt首次全局图标字体初始化另耗约1.3秒，不把已就绪UI数据冒充整应用冷启。真实V2播放、新主题与导出验收尚未完成，**未构建新包、未获真人认可**。新增2byteskill是用户授权本次整理，不是恢复出的历史原件。

**自动验收完成 · 2026-09-10 真实呈现/filmstrip/字幕V2**：最终独立包`dist/studio-visible-v2-20260910-r2/2ByteASR/2ByteASR.exe`，运行2b7648b，12,095,229字节，SHA256=`1cf1620ac72bee7549935501c85e72dc47a8260dcc3c84c904d846d9c8b3089d`；485输入/473原文件/249内嵌模块Build Truth一致。双1080p60静音、600cue/Web负载，20秒真实GPU-WGC画面去重：r2 4× V1/V2=59.90/40.38fps、最长重复133ms；1×=59.95/38.08fps、最长100ms。显隐/seek恢复、filmstrip11门、真实Grok位置15门通过；真实按钮HTML/重导入/失败恢复/包内成片导出全链37门通过。两轮浏览器截图定向修复已完成；90帧源码与冻结透明MOV位置包围框差均为0。旧包/用户工程保留。真人状态accepted=false，USER VERIFIED: NOT VERIFIED。详细根因、失败样本与口径见[完成计划](../../exec-plans/completed/2026-09-10-visible-playback-filmstrip-theme-v2.md)。

**双轨与主题恢复 · 2026-09-09 最新快照**：运行提交03c4c19；默认选V2时共享图与播放层二次选主轨冲突导致的静音已修，GUI逐点像素校验改为保持原语义的批量计算。源码真实控件1×/4×矩阵24/24，602秒实录最长零样本47.542ms、GUI最大55.528ms；109/120谱窗满足双频SNR>20dB，11窗有应用callback之后的额外宽带成分，保留失败，不能称频谱全通过。原首轮音量归零干扰、错误倍率审计和模板入场覆盖缺陷均保留原证据，不复用其通过标签。

AI代码阶段默认900秒总限、240秒无活动，保留候选单独重试；明确无正文错误与本地北极熊降级。源码/最终冻结模板各7/7，真实六帧Alpha57/225/255/255/255/88，原生应用及导出通过；310秒状态是fixture，**真实Provider请求0**，外发被自动审批拦截且字段确认待答。独立浏览器file URL亦被工具策略拒绝，未把应用Renderer验证混称为双击浏览器通过。

最新独立包`dist/studio-recovery-20260909-r3/2ByteASR/2ByteASR.exe`，12,049,098字节，SHA256=`5ff779f2876f917629cc9947b4b1032f00415fbd33a93376a4bfb09b4d0fc86b`，配套onedir须完整保留。467输入/455原文件/241内嵌模块Build Truth一致，包内身份03c4c19、SourceSHA=`ae1b14168ab2501b7c4be931051c9cbdfb4eee8e73e6995b453b6b3817539f0a`。最终包真实工程五组各4/4；诊断实际1×/4×、暂停/seek/显隐矩阵24/24，连续602.014秒WASAPI：120/120双频窗、最低SNR68.581dB，59,901个10ms窗无静音；GUI p95/max35.653/50.398ms，单端点/代际、underrun0。真实工程约873ms审计截图等待单独注明，生产字幕选行仍偶见150～220ms刷新，不称固定FPS/200ms全通过。未观察到Node/CMD/系统权限窗口，本轮子进程已正常退出；旧包和两份用户工程哈希未变。详见[本轮根因、时间线、commits与验收账本](../../exec-plans/active/2026-09-09-dual-track-provider-recovery.md)。真实Provider/独立浏览器两门仍未关闭，`accepted=false`，`USER VERIFIED: NOT VERIFIED`。

以下为此前交付的历史快照，不能代替上述最新版本及验收状态。

**四项P0限时收口 · 2026-09-09**：本轮入口为上一轮收口，最新生产/验收提交`83fe30f`。只处理进程启动诊断、多轨音频恢复、阴影输入及AI阶段超时；未重做Timeline/Balatro/ASR。69项不同定向测试通过，真实录播225.218秒短流程19项通过（含V1→V1+V2、暂停/seek、V2显隐、AI保存主题预览）。双轨+预览150秒段GUI最大间隔281ms、PCM最后写入最大间隔47ms、follower采样帧龄最大119.93ms，无无声采样、underrun=0。按用户实用标准收口，不追200/250ms或固定FPS。

进程日志默认启用，含受控私有Node、隐藏Chromium/CLI、回环服务器和窗口身份；本次短流程未观察到意外窗口，但原始“Node认证”弹窗标题/路径/PID未捕获，仍不能定性。双轨音频端点死亡后当前位置恢复已实测；短输入导致amerge提前EOF与失效进程误判已修。阴影草稿覆盖和派生recipe读错已修，普通/VisualGraph真实输入、Undo/Redo和原生字幕帧已有证据。

`c40072a9a1414f4d8594c653854bb537` 原日志证明概念62.156s成功、第二阶段238.109s被共享300s取消。已独立阶段计时/ID/候选落盘与“重试主题代码”，原始北极熊JSON入fixture。本轮唯一真实grok-4.6主题代码请求275s仍无正文，安全结束，**真实主题代码成功生成仍未关闭**；没有第二次请求、降级模型或替换设计。额外服务健康测试在HEAD同样失败，保留存量边界。详见[本轮计划](../../exec-plans/active/2026-09-09-four-p0-short-closeout.md)。`accepted=false`，`USER VERIFIED: NOT VERIFIED`。

**本轮唯一新EXE**：`dist/studio-p0-closeout-20260909/2ByteASR/2ByteASR.exe`；11,848,720字节；SHA256=`40808719927b4e58758994607d0c0bdf3fcc20834fc6031cb92e2e383283cf18`。112秒构建，59.953秒包内短测11/11；双轨+AI预览GUI最大250ms、音频无中断、underrun=0。Build Truth核对460输入、448原文件、235内嵌模块，错误0；最终独立启动INTERACTIVE6324.831ms、正常exit0，进程内指纹`c6c25c2dfe2e2311a0d7ca85afbf4b16b38aa89c724b2cc7698b86072b09e89b`对应运行提交`83fe30f`。包内元数据临时名曾使第一次启动身份缺失，已仅改正资源名并重新启动核对，EXE没有第二次生成。onedir须保留整个配套目录；此为带上述未关闭项的可测试包。

**强制收口，保留未通过验收 · 2026-09-09（第70次更新）**：用户16:53要求20分钟内结束。分支feature/subtitle-studio；生产运行6b22b27，收口前HEAD4d497a9仅增加AI审计初始ACK读取修正。本轮20个实现/验证提交已保存；不再新增构建、模型请求或性能实验。[简洁交接](2026-09-09-long-project-closeout.md)、[活计划](../../exec-plans/active/2026-09-long-project-timeline-follower-design.md)、[完整诊断](2026-09-long-project-timeline-follower-design.md)。

r8已构建并完成一次收口启动检查：INTERACTIVE 5764.190ms、正常exit0。EXE `dist/studio-long-project-20260909-r8/2ByteASR/2ByteASR.exe`，SHA256 `e0f9e772c945b3c36d07efc0b655f8635eec554ba5778dd8797e465478f5e3e7`，运行6b22b27；不包含4d497a9审计脚本，未启动r9。

r8真实时间轴功能5门、边界7门、完整60格183门及反馈27门通过；pan GUI p95/max14.622/43.521ms，scrub34.283/116.897ms。完整300.000893秒V2/V3约35.60/35.67fps，但V3最大ACK253.320ms超250门。Web1×/2× p9524.794/32.222ms且30个当前目标ACK通过，但3次暖变化205.66–240.50ms超200门。r8 AI首次ACK审计失败，后续脚本修正仅语法/导入通过，未重跑；r7原稿真实按钮37门和实际成片、透明MOV180帧对新版LIVE一致是已有证据，不能冒充r8全链通过。

用户授权音频预览复用现成索引已实现，端点/共享graph/时间映射/规范导出不变；直接PCM窗口10/12相同，尾部起点差0.167ms及4×波形差异仍保留，连续参考另证内容无损。唯一获准额外模型修复已消耗且空响应；原稿作者CSS审美承诺差异未改。正式全仓/旧契约失败未包装为通过。

本次只运行一次10.36秒最小检查（Python/Node语法、审计导入、15个定向测试及一次EXE启动）。无未提交生产代码，文档/失败索引收口入库，既有dist-prev备份保留。tmp先前清理14份重复索引释放161.54GiB，收口前C盘空闲193.35GiB。下一轮**只做阶段A十分钟范围pan/scrub**；B视频、C固定主题分别后续单独处理。`accepted=false`，`USER VERIFIED: NOT VERIFIED`。

**新一轮工程交付，仍有未关闭验收 · 2026-09-08（第69次更新）**：入口`339215a6cc8ad2dbe259c51c390d80f91cf343b4`，运行源码`ad3dc5c97b1fbac51bdc57bc28b12484f7685e12`。用户确认保留ffmpeg V2并授权H盘素材只读。13个逻辑提交实现官方登录/会话保护、真实就绪门、V2显式代际/PTS、独立音频端点、共享音频图、G试听事务及Web/暂停优化。详见[交付计划](../../exec-plans/completed/2026-09-studio-startup-audio-login.md)、[独立报告](2026-09-studio-startup-audio-login.md)；未关闭项单列[活计划](../../exec-plans/active/2026-09-studio-reliability-remaining-gates.md)。

最终源码/冻结reliability各129/129：18起播+18间断PTS/PCM矩阵、G30轮原生帧/WinId/事务、暂停偏移0ms通过。首次zoom最大76.263/21.306ms，连续zoom p95=11.010/10.564ms；1/2/4×连续播放GUI p95均≤13.6ms，首次play最大≤31.7ms。源码Studio冷957.790ms、实际Home重开430.136ms；r3带加载截图为1347.392/644.826ms，无截图r2为987.841/406.591ms。源码MainWindow首paint另为7.761秒，加载期间仍有150.84ms GUI长帧；100–150ms淡入尚未实现，不将Studio就绪指标冒充整应用冷启完成。

真实FLV源码4×五分钟300.006s/300.094s PCM、冻结1×20分钟1200.102s/1200.164s PCM各13/13，单端点/代际/欠载0，冻结实际回调p95/max10.537/31.843ms，seek/热切与GUI锁700ms后仍输出。最终WASAPI实录1222.5s的240个对齐窗最低相关0.989897，额外6秒浮点相关0.999999846；旧源码低相关实录和同进程失败样本保留。**长测Clock/设备观察偏差最终−186ms、绝对p95=174ms，不能宣称同步精度全通过。** 真人OAuth/扬声器听感、冻结G前台DWM证据及KI-23单帧整窗闪黑继续保留。

源码/冻结providers各23、live-edit各102、feedback各27（含五种实际成片音频图）和Web功能各9通过；KI-24默认0dB图与KI-26暂停锚点已关闭。Web原生ACK间隔p95从本轮基线57.66/77.11ms降为源码30.056/28.890、r3冻结28.134/29.137ms；冻结30操作max254.140ms仍略超250ms，KI-25长尾保留。核心50、实际ffmpeg/时钟14、增益修饰键5、进程/主题58等定向测试通过（集合重叠不相加）；p68基线与当前同样17通过5失败；正规入口编译通过，pytest3%两失败后90秒结束，旧发布卫生3项仍在，不称全仓绿。

**最新独立EXE：`dist/studio-reliability-20260908-r3/2ByteASR/2ByteASR.exe`**，2026-09-08 23:00:25 CST，9,533,249字节。EXE SHA256=`6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3`；SourceSHA256=`11fd6e76d97dd9ba931e9f97f6920dca277068f88881d4dfe91b4d388e6444e9`，442输入/430原始文件/226归档模块/1spec/2 Balatro资产核对一致。onedir必须保留配套目录。旧live-r1 EXE、既有备份和用户数据/配置/CLI凭据均保留；后续文档提交不改变运行源码指纹。

**上一轮已交付，以下为历史快照 · 2026-09-08（第68次更新）**：入口 `b8c3cd5`，分支 `feature/subtitle-studio`。计划 [实时时间编辑/前景/Web/CLI](../../exec-plans/completed/2026-09-studio-live-timing-providers.md)，独立 [交接报告与逐帧证据](2026-09-studio-live-timing-providers.md)。旧包及用户数据保留。

时间轴移动/两边 resize 使用独立临时边界与单次多轨事务；LIVE 绑定代际隔离，并修正175% DPI下阴影缓存原点二次缩放。最终源码/冻结各102/102，120指针帧输入→paint p95=4.721/3.884ms；拖动期间实际磁盘写、正式ASS提交/完成、LIVE编译均0，release一次。20轮动态偏移模糊阴影的交接/播放/seek/undo/redo连续原生帧通过。

Web已移除生产整段录制，改为消费者独立页面、单在途最新时钟，透明终帧与原生上传ACK隔离旧帧；源码/冻结功能各9/9。最终源码/冻结冷首真正Web帧1354/921ms；暖1×/2×为80/160与65/140ms；原生ACK间隔p95为56/75与53/55ms，30操作最大224/258ms。**稳定30fps、40ms及冻结250ms目标未达（KI-25），不得称性能全通过。** 16:9及4:3原生图与透明边界已核对，不裁视频掩黑条。新Balatro Dealer Press六对象及机械入退场已实现，实际MOV解码六帧对LIVE可见像素MAE=0.43–0.69/255，边缘alpha=0。

Antigravity Home/Studio共享会话、模型目录与实际模型选择，真实High完整设计95.875s；最终源码/冻结provider检查各13/13，High保存重开且实际schema设计29.319/12.322s。Codex官方CLI0.147.0通过已有会话真实设计和图片；冻结schema设计7.886s，独立Luna完整网页223.75s含修复，Sol完整网页仍有120s超时。**新OAuth登录/取消/退出的用户交互未验证，唯一人工gate为新EXE内主动操作官方登录流程。** 不自动读取或复制CLI凭据。

**上一轮独立测试包：`dist/studio-live-20260908-r1/2ByteASR/2ByteASR.exe`**，运行提交`810dad7d66d6cb98908b7327c50955862a1b95a1`，2026-09-08 19:16:29 CST，EXE 9,432,703字节，431源码输入；419原始文件逐字节一致、11归档模块code object一致、1构建spec，新增主题资产另比对。SourceSHA256=`dd2eddeb5837fdf94bd9a4b61e053be824382e599809cb0f3974944f85ff6c79`；EXE SHA256=`048507e9fd50af5872cc1e6ac6d7d2f7bfb00fa3cba7b4ff5ccb094d40f1a570`。后续测试清理/文档提交不改变该运行源码指纹。

19文件147项定向断言通过，round14补齐两窗口清理后5项与正常退出均通过。冻结既有反馈22/22（V1/V2/适配/G/PCM及−12dB真实导出幅度比0.250269）；源码两次暂停静止门失败，带时钟探针一次22/22但观察到54ms heartbeat校正，**源码暂停收敛稳定性未通过（KI-26）**。正式入口编译通过，pytest6%处90秒结束；accuracy_consensus仍2失败4通过，发布卫生仍3个旧问题，不宣称全量绿。下一阶段先收敛Web与暂停，再做默认0dB共享音频图KI-24、长录播呈现/声卡实测、波形LOD/完整恢复矩阵、五主题组件与发布门。

> 维护规则：每个里程碑完成时更新本文件（快照 + 健康度 + 变更日志加一行）。
> 新 Agent 首读顺序：`AGENTS.md` → 本文件 → `docs/exec-plans/active/`。

**视觉验收偏好（2026-09-08 用户最新明确指示）**：不再使用 agy 评审。GPT/Codex 后续均使用自身视觉、审美和判断；此前 agy skill/文档中的通路要求已被本指示取代。

**上一轮快照，以下数字属于旧交付**：2026-09-08（第66次更新，Studio主题完整性/工程库操作/实时字幕拖动已通过源码与冻结验证；整个窗口偶发闪黑未复现，保留KI-23）· 分支`feature/subtitle-studio`。

本轮计划：`docs/exec-plans/completed/2026-09-studio-theme-drag-continuity.md`。补齐grape自绘时间轴；复用菜单在Show前换肤，临时parentless控件被收养时撤掉错误的完整窗口QSS，修正字体下拉奶油残留。主页工作台按主题使用独立区分色，工程库状态/继续编辑居中对齐、少工程时顶对齐，Hub孤立分隔线移除。下拉箭头/勾选、图标与审核卡字体接入现有语义样式。

字幕拖动改为24ms合并输入与栅格变换，期间无ASS编译/撤销写入。松开一条事务，取消/撤销恢复像素；迟到普通LIVE不得在ASS恢复后复活。额外修正多轨提升的普通字幕未加入样式失效链，避免撤销只动框不动文字。冻结38次变换P95=5.87ms、最大6.42ms；主题应用0.678–0.822s，均是本机合成测试工程口径。

**上一轮测试包：`dist/studio-polish-20260908/2ByteASR/2ByteASR.exe`**，运行提交`f9c8ac3`，2026-09-08 13:36:15 CST构建，1,433,403,327字节/421源码文件。SourceSHA256=`ba1d1e41104b4aae8443a4892f3b8f16eda8421011dc117a3ece95a4f5783f59`；EXE SHA256=`da6bab0c986a025f80b287b0afb23296728a1f8e8d1fdf93b666c71f3e096abe`。源码指纹匹配、8个新SVG资源逐文件一致，旧运行包/用户数据保留，dirty仅源于入口已有未跟踪备份。

验证：15文件123项定向通过；源码及冻结UI34/34、原反馈22/22（G/输入保护/undo/保存重开/适配原生像素/1×2×PCM首尾/热切速/seek/−12dB实际导出）。冻结证据分别`tmp/theme-track-playback/frozen-/20260908-133837/`和`20260908-134010/`。六秒三轨起播77/94ms，GUI回调间隔P95约16/18ms，首尾PCM完整、trim=0，输出幅度比0.25027；不等于声卡外录或20分钟真实录播听感。152次全窗80ms采样未复现闪黑，不能排除单帧。

健康度限制：正规`run_tests.bat`编译通过，但3%已有2项ASR fallback断句失败后停滞，90秒终止该入口拥有的进程树；单独复现`test_accuracy_consensus`为2失败4通过，相关识别代码本轮无差异。发布卫生仍3项旧文件问题。下一阶段优先统一默认0dB工程的预览/导出音频图（KI-24）、建立长录播与呈现/声卡实测，再做时间轴/恢复矩阵、语义组件和GPU合成原型。

上次交付（第65次快照；以下是上一轮记录）：

本轮计划：`docs/exec-plans/completed/2026-09-theme-track-gain-playback.md`。深葡萄紫/酒红/粉白为独立grape主题，旧主题保留；主页工作台卡跟随主题。Fusion仅初始化一次，窗口拥有QSS，隐藏Studio首显补刷新。源码同窗口主题基线5.6–5.8s→约1.5s（含采样），新EXE五主题应用0.723–0.790s；不宣称所有工程均零延迟。

适配下拉重置位置/缩放/旋转形成完整显示、填满画布、拉伸预设，支持撤销/持久化；主轨几何也进入真实像素合成。G或轨道菜单调整−60…+24dB逐轨增益，Vn/An关联轨共享值，支持撤销/保存与最终成片；输入文字不抢G。旧工程未设置增益时保持原导出声音路径。

音频起播/热切速等待当前代际预缓冲，正常解码退出保留PCM，自然片尾排空ring/sink；AAC近起点避免输入seek重复priming，1×直通、变速刷新后裁回请求长度。三轨6秒测试：1×/2×提交1152000/576000字节（6/3秒），首尾信号均存在、trim=0、每次播放只有一个运行代际；起播83/116ms，GUI P95约17ms，最大39/22ms。暂停恢复、热切2×、seek通过；−12dB轨道在真实成片中幅度比0.25027。该证据是Qt音频输出提交数据，尚非用户20分钟素材的外部录音/真人听感。

**交付EXE：`dist/feedback-20260908/2ByteASR/2ByteASR.exe`**，运行源码提交`ebb793c`，2026-09-08 12:14:38 CST构建，包大小1,433,355,997字节/420源码文件。
SourceSHA256=`935d73245c08abced7096cbb69806e42f70b00ef94da6a376ef92213124a28d1`；EXE SHA256=`d408b96139aa5ccf09e591fddf46dc48adf2bd74439e2c5e82807649f89b7670`。包内指纹与当前源码逐文件hash一致；入口未跟踪旧备份保留，BuildIdentity仍显示dirty。
冻结证据`tmp/theme-track-playback/frozen-/20260908-121654/`22/22；最终源码像素证据`tmp/theme-track-playback/headed-/20260908-121315/`22/22，五主题、真实mpv适配和主轨缩放、G对话框由自身视觉复核。16文件132项定向回归、编译门通过。正规全量单进程入口未完成（3%已有2失败且长期无进展，终止后按文件隔离）；发布卫生仍有3项既有旧文件问题，不宣称整仓全绿。原`dist/2ByteASR`运行实例、pipeline包和旧备份均保留。

上次交付（第64次快照；以下数字为上一轮记录）：

本轮五项请求（计划：`docs/exec-plans/completed/2026-09-playback-export-recovery-design.md`）：
叠加解码已改为自托管ffmpeg进程+有界BGRA管道，代际隔离、有限重试、关闭回收；V2/V3、变换、透明度、六种混合、绿幕通过完整视频图进入Native/Advanced成片。
Ctrl+Shift+P打开性能页并复制时钟/合成/逐clip解码/保存数据。autosave捕获完整dataclass媒体图，活动编辑事务延期，会话分文件，generation防迟到写，摘要与恢复轨/clip数双校验，旧工程格式兼容。
时间码、样式折叠组、运动预设、媒体搜索等高频组件迁入`design/studio_qss.py`，四主题共用参数。12项真实导出测试、5项保存故障注入、2项诊断/设计及既有相关回归通过；解码3项真实进程测试通过。
headed证据`tmp/pipeline-headed/20260908-103058/`：三轨1×/2×发布约63fps、合成P95约4ms，双向seek62/78ms，关闭297ms且子进程全回收。该发布计数不代表显示器实际帧率。四主题与原生mpv截图由自身视觉验收，用户真实操作反馈尚未采集。
导出增加无损临时合成阶段，耗时/磁盘开销相应增加；不在本轮扩展音频图导出或跨实例编辑合并。

**新EXE：`dist/2ByteASR-pipeline/2ByteASR.exe`**，85f2718，2026-09-08 11:02 CST构建，1366.4MB/416源码文件。
SourceSHA256=`20b4b0f440da89a594488d60f7b6bd822b1e37d874e10bff4fd16c8e87c3281b`；EXE SHA256=`edccbf7f5f560e585fb212f2d81ae4e9b5eb4bd2a34bd8832b1e62b8cfafbcb4`。
冻结最终证据`tmp/pipeline-frozen/frozen-20260908-110621/`：8/8检查通过，1×/2×样本、主时钟与两路叠加seek到1000ms一致、诊断排版/复制、3轨3clip恢复、真实导出0.5秒/5帧/10fps及像素、关闭93ms且所属子进程全回收；包内与当前源码SHA一致。
原`dist/2ByteASR`被现有实例占用，未关闭实例；首次清理中断触及的59个旧资源已按旧清单恢复并字节校验，清单缺失0。既有`dist-prev-8f242df-prebuild/`未改动。
测试健康：18文件132项定向回归、编译门通过；整仓发布卫生门仍有3项存量失败（旧备份目录两项、round46旧脚本私人路径一项），未宣称整仓发布门全绿。

上次交付记录（第63次快照，以下是当时行为；Qt叠加解码与代理约定已被本轮替代）：

本轮（用户十项反馈一次修完，plan：`docs/exec-plans/active/2026-09-playback-lifecycle-ui-batch.md`）：
**P0-1 视频 clip 尾部残留根治**——三条同族路径收口（tail/degenerate keep-mpv 早退补合成器 resync +
audio-only 兜底分支补场景 suspend，不变量"无视频层⇒场景必 suspend"），headed 实录 1x/2x/暂停 seek
越过最尾 clip end 全清、seek 回场重入场；**P0-2 返回主页楔死根治**——8636ab8 引入的转换极性反转 bug
（注释称默认 inline、代码默认跨线程=五十一轮楔死根因回流）以确定性 drain 修复（removePostedEvents→join
转换线程→再卸 WMF 会话），播放态 5 轮往返 hub close 0.6-0.8s 无楔死 + 关闭链 PROJECT_CLOSE_STEP 分段
trace；**P1 多轨倍速**——播放态转换限速（≤62fps/层，暂停/seek 收敛不受限）+ 合成渲染合帧（12ms 下限），
headed 1x 双叠加合成发布 30.5fps、2x 合帧 46/56；**UI 批**——时间码 chip（等宽+总时长层级）、「剪辑」tab
统一视频 tab 圆角分组卡语言、plum 主题整体重设为"暖夜炭/奶油绿"（key 保留，settings 兼容）、typography
全档 +1（body14/small13/caption12）、工程库 toolbar 40px 统一+视图切换图标 install_themed_icon 注册
（烘焙色根因）、紧凑列表整行可点重设计。agy 五轮视觉评审全项通过（两轮抓出行塌陷/图标不可见并修复）。
回归：新 3 项+播放链 6 文件 52 项+主题/UI 12 文件绿（p25/p0 两文件 6 项存量失败顺手转绿）；失败均 HEAD
存量 stash 对照。新记 KI-21（关联音轨 clip 范围数据面）、KI-22（offscreen 思源度量膨胀 harness 陷阱）。
提交 694b381+801b577+8f242df+60f3e57。**EXE 已重建入位 dist（8f242df，2026-09-07 23:40 CST）**：
1362.1MB/407 源码文件，SourceSHA256=`f43a6b729da337b660613e62785f5eb28238bea6c5ab855b06f4246e73f8070f`；
frozen 冒烟：argv 开合成三轨工程存活 24/24 采样（120s）+ identity SHA 一致；旧包备份
dist-prev-8f242df-prebuild（9a7d18a 版，隔代 7bc24e8 备份已清理）。
证据 `tmp/round52-feedback/`（verify_playback.log / verify_lifecycle.log / shots/ / crops/）。
待用户真机验收（尤其暗色新主题与暗色下工程库图标）。

上次 EXE 交付记录（第62次快照）：
Studio 视觉与性能修订（首页识别卡/工作台缓存封面/视频面板圆角分组/V2蓝绿区分/波形缓存/导出画布借用）。
`dist/2ByteASR/2ByteASR.exe` = `9a7d18a` + 6 文件工作树版本，2026-09-07 12:19:50 CST 构建。
EXE SHA256=`7d620da0a75c031f95c56a2836830bac367f59a9dd03ab522b6ad6b0bc38ef3c`；
SourceSHA256=`71c55b2527665c79ae58162378a20f74bf56bf1f67a9a8ea07337f6fcbb71ae1`（405文件）。
冻结验收 `tmp/studio-polish-build/20260907-121949/`：不同帧 59.8–60.2fps，冷首帧179-229ms、
双向seek86-126ms；`audit-slate-122836` 复验通过。旧版完整备份 `previous-build/`。
对应完成计划 `docs/exec-plans/completed/2026-09-studio-visual-performance-polish.md`。

上次 EXE 交付记录（第61次快照）：
用户新反馈落实于 `9f0e867`、`fd9153d`、`c45dc87`、`89961e3`：思源Medium/Heavy、首页主要入口、
模型会话排序、统一高级设置、Studio边距与视频面板、V2加载/seek/音频/60fps呈现。
上一版包=89961e3 + 当时6个既有产品diff，2026-09-07 08:56:19 CST构建，现已由上面的新版替代。
EXE SHA256=`64ed892d95c6e00b20808393b85a45d708574d84de2b7c038e80c5e29ad5d39b`；
旧版备份在 `tmp/home-v2-exe/build-20260907-085616/previous-build`。
SourceSHA256=`1a48abc9f2c7d3b1fe52e6e38297d54856fa13575f1b7a8292a529db41629ec3`，403源码文件。
本轮92项不同测试通过（分文件隔离Qt进程）；正文实际Medium500，标题与主要动作Heavy800，四主题已核验。
最终冻结包复测090259：冷首帧215ms，双向seek69/60ms；不同帧发布59.8–60.3fps，mpv实际提交59.2–60.2fps。
视频/音频相对项目时钟误差p95≤88/73ms、二者时钟差p95≤59ms。090033首轮首次播放曾48fps/画面p95滞后328ms，
同一包重跑未复现，仍作为启动波动保留跟踪，不宣称任何负载都稳定60fps。指标不代替外部声卡/显示器延迟测量。
当前H264可在EXE原始1080p60路径直接显示；旧“frozen一律强制代理”结论已被实证推翻，白名单外源仍走代理。
用户真人验收待反馈；隔离验收不修改用户工程、配置或输出。


## 一句话现状

首页主CTA现为23px Heavy/64px高，按下有圆润反馈，识别启动有约480ms轻过场；独立Studio入口与顶部三入口加强。
通用内容区收紧，三角色与模型名放大；选中模型置顶，取消本次保留位置，缓存面板重新打开恢复排序并回到顶部。
应用设置集成原高级选项并保持保存/取消事务；Studio去多余侧边距，视频工具按变换、叠加、抠像、混音分组。
V2已验证加载前最新seek回放、暂停最近帧保持、恢复预滚清理、向后seek音频代际重置和60fps解码直达发布。
上一轮证据：`tmp/home-v2-exe/audit-20260907-090259/`当时冻结同步/界面，
`tmp/ui-polish-recovery/v2/20260907-085647/`普通与高级LIVE、45%透明度、变换框、隐藏/离场/关闭全部通过。
以下编号轮次为历史记录，冲突以以上当前快照和运行证据为准。总恢复计划继续跟踪用户验收，既有无关diff保留。

五十轮（2026-09-06，用户四项反馈，dev 全闭环+EXE 叠加三层根因根治）：**①V1/V2 同显**——dev 侧暂停态
seek 丢失重试（WMF LoadingState 吞 setPosition+signature 去重早退）修复后 7/7；EXE 侧再挖三层：
暂停判据 500ms vs 可见判据 42ms 不一致 / 1.2s 固定重发活锁 / **frozen 直通 h264 恒无帧（终局）→
frozen 一律强制 ffmpeg 代理+3s 重同步**（四十四轮代理路径本就是 EXE 唯一实证可显示方案）；
进程内 painted=1 铁证，PrintWindow 抓不到半透明子层、真屏被全屏游戏遮挡——待用户真机裁定。
**②变换面板统一宽 96+缩放默认等比链锁**（fa5s.link/unlink 可关）。**③主轨层（mpv 承载）画布 gizmo**
——_base_layer 保留+选中画框可拖拽（V1 position_x 0.5→0.535 实证），无叠加层时保持可见，锁定轨
不响应。**可观测性**：SECONDARY_*/COMPOSITION* trace 白盒化（本轮定位全靠它）。单测 48 绿。
**构建铁律**：worktree 构建必须拷 tools/ffmpeg+tools/mpv+third_party（gitignored，spec 静默跳过=
整窗平色假回归，浪费两轮二分）。

四十九轮（2026-09-06，用户跑四十八轮 EXE 两项，全闭环）：**①时间线白屏根治**——四十八轮
`role_label` 实参误传泳道绘制函数（形参在轨头函数上）→ paint 内 TypeError，frozen EXE 吞异常
=时间线整片白屏（stderr 落盘取证）；修=泳道函数补透传。**KI-18"布局敏感 UAF"证伪结案**——
S 系列二分的"布局翻转"实为 checkout/cp 致 timeline×vtrack 文件组合错乱（带参调用×无参实现），
同一 TypeError 三副面孔：EXE 白屏/offscreen 段错误/dev 回溯；skip 移除 34 绿。**②首页像素级
回退 64bce08**——worktree 双版本抓图+提交二分：总根因=03bd900 把 `settingsSurface`（首页内容
宿主）垂直策略 MinimumExpanding→Maximum（首页塌缩+大片空白，单行=全部 1.6% 回归）；连带
spacing/图标回退；app 级 surface_qss 首页选择器对 MainWindow 恒不渲染（窗口级优先）实证摘除。
**验证**：工作树首页 vs 64bce08=0px/max-delta 0；dev headed 时间线 12 项过+agy 确认完整渲染；
EXE=8beb621 入位 dist。存量新记：test_p237/editor_defaults（5879af0 即败或被 KI-18 掩蔽）。

四十八轮（2026-09-06，用户跑四十七轮 EXE 实测四项，全闭环）：**①A2 图标擦除补漏**——泳道堆叠
[V2,**A2**,V1,A1]，A2 音频行夹在视频区联合矩形内，悬停其 solo/皇冠命中快速路径 1（只补视频
泳道）→ 补 `_paint_linked_audio_tracks`。**②拖拽换轨语义重做（agy 判定）**——用户要"谁当主
画面"的层级支配权非序列插入：V2 片段拖到 V1 泳道=两轨 z 层对调（复用 reorder 命令可撤销）+
双泳道高亮+「⇄ 松手交换 V1/V2 层级」交界指示条；轨道头 ⠿ 抓手+OpenHand 光标+tooltip+角色
文字后缀。**③V2 完全不显示真根因**——`set_composition` 的 `track==base_id` 启发式在层列表缺
主轨层时（播放头在 V1 空隙）把叠加层误判"mpv 已服务"跳过→只认 primary_media/源路径相等；
HEVC MOV 端到端复现（libx265 样片→代理→painted=True）。**④主页回滚**——识别方案卡分档
尺寸/方案行撑满/内容区布局恢复 927fdad 形态。**⑤argv 工程直开**（agy 发现 .2byteproj 被
_supported_paths 丢弃回退首页，此前两轮工程冒烟实际未开工程）+延迟 800ms 等 splitter 定型。
**KI-18**：dev 环境 open_project 触发 Qt6Widgets 6.9.2 固定偏移确定性 AV——同语义代码布局
翻转实证（无逻辑 bug），offscreen 触发测试 skip，**EXE 布局独立经 argv 真工程 120s 冒烟裁
定通过**。单测 67 绿+1 skip；EXE=f30a772 已入位。Deferred：splitter 恢复无窗口尺寸适配/
轨道头⇅一键对调按钮/右键设主画面轨。

四十七轮（2026-09-06，用户四张真机截图八项反馈，全闭环）：**①主页右上角删「双语」「剪辑
助手」**——`_sync_navigation_chrome` 改编辑态显示（clip_assistant 曾是 hub 反显；bilingual
已进 overflow 菜单，加防回弹守卫）。**②V2 轨道头图标"划过即消失"根治**——paintEvent 两条
快速路径（视频区 invalidation 只画播放头/头部列只补音频+说话人图标）在清背景后不补画视频轨
图标；修=快速路径 1 经新 `_paint_video_lanes` 全量补画泳道、路径 2 补 `_paint_video_lane_headers`；
**阴性对照证明探针有效**（禁用修复→真实 update(rect)+grabWindow 测得图标被擦）。**③Audio
master 可取消+全轨混音**——`audio_master_mode` 新增 `mix_all`（皇冠再点=取消，`audio_master_track_id`
返回空不再回退 primary）；`AudioPlaybackGraph` 无 master 时 mix 决策（mpv 出 base+叠加层走专用
sink，首个复用常驻引擎、2+ 层池化上限 3；多 solo=被 solo 轨全响）；AudioMasterCommand 携带
(track,mode) 可撤销；面板模式下拉加 "Mix All · 全轨混音"。**④片段 V1↔V2 双向拖拽**——V2 丢
进 V1=`overwrite_insert_segment` 序列覆写插入（split 对齐边界、总长不变、外来 source_path
合法化）；V1 segment 拖上 V2=提取（delete_segments 波纹+叠加轨建片段）；均 CompositeMediaCommand
（EditSequenceCommand+media_graph 一次撤销）。**⑤审核模式补眼镜图标+工具行图标统一**——走
themed role（随主题重着色，弃 GREEN 字面量；button_role 元组补 review/find_replace/clip_assistant）。
**⑥工具面板头「字幕显示」（文A）按钮删除**（与工具栏双语重复）。**⑦V2 视频不显示根治**——
叠加层可播放性改**按编码判定**（WMF 安全码白名单 h264/avc/mpeg4；iPhone HEVC MOV 此前按后缀
直通=解不出帧恒不可见）+**同源强制代理**（V1/V2 同文件时 compositor 把 source==mpv 的层当已
服务跳过→V2 直接不渲染）。⑧agy 评审 8.2/10 四目标全确认；顺手修 A1 空轨压暗盖轨头。单测 16
新增+回归 200+ 绿；headed 22/22。遗留（进 plan Deferred）：00:00 手柄穿模轨头/音量滑块原生蓝/
图标列栅格对齐/批量替换 overflow 可见性。

四十六轮（2026-09-05，用户三项，真机工程完整复现）：**①"V2 只有声音没画面"根治**——用
用户的真实 autosave 工程（61min FLV 主轨+桌面 1080p60 MP4 叠加）headed 复现：层收到、
播放器有帧、polys=0 不画——播放中帧 pts 滞后请求 316ms>42ms 硬容差恒判不可见（四十五轮
headed 用 360p 小帧=假阴性）。双修：播放态可见性改**帧龄判据**（age≤600ms 且 delta≤1500
即画；暂停静止时 age 增长自动回落 pts 精确匹配）+暂停态 seek 改**播放至目标帧自动暂停**
（_on_frame 收到 pts 距 wanted≤500ms 即 pause；替代四十五轮间隔 0ms 的 play/pause 对）。
真机场景验证：播放 opaque 0→30015、暂停 scrub 大文件 1-4s 帧精确落位（51633≈51548）。
**②轨道头拖拽换序**——按住轨道头名称区上下拖，悬停泳道高亮，松手整轨对调（z_index+
泳道同步，可撤销；音频行映射回所属视频轨）；headed 实测 ['V1','V2']→['V2','V1']+撤销
恢复。**③面板 Premiere 重排**——「运动」组（位置/缩放/旋转+不透明度/锚点双值同行）
→「混合」→「绿幕抠像」+画布直接拖拽提示。headed 5/5；单测回归 21 绿；agy 过期
（内置兜底评 8/10）。

四十五轮（2026-09-05，用户两项+agy 评审三轮 9.4/10）：**①视频片段自由拖拽**——拖拽机制本就完整，但 moved 只看水平位移（纯纵向跨轨拖拽被当成点击）+泳道 V1顶/V2底与渲染层级相反（Premiere 是 V 序号大在上）→泳道反转（z 序越高越靠上，V1 永远最底）+纵向触发+`reassign_video_clip` 拒绝叠加片段进主轨（序列驱动会被覆盖）；**②"导入视频不显示"深层根因收尾**——WMF 后端暂停态 setPosition 不推新帧，叠加层 pts 恒停第 0 帧被判不可见（像素断言实证 polygons=0）→暂停态 seek 后 play/pause 对冲刷一帧；**③ADR-0005 落地**——`VideoClip.effects`（blendMode 6 值+chromaKey 契约全钳制，旧工程兼容）+numpy 色键（RGB 距离掩码→alpha，溢出抑制）+QPainter CompositionMode 混合+LRU 帧缓存；视频 tab 数值行全换 ScrubDoubleSpinBox（按住左右拖调值）+混合模式下拉+绿幕抠像组（取色/相似度/平滑/溢出）；效果 scrub 即时预览松手提交可撤销。单测 6 新增+p74 更新 21 绿；headed 5/5（**色键像素断言 before=75969→after=945**）；agy 三轮 6.5→9.4/10（抓出截图方法论问题/文案残留/穿模截断，全部修复）。

四十四轮（2026-09-05，用户五项）：**①429 限流根治**——进程级自适应节流（429 指数抬高
最小间隔+公共冷却，成功 20 次回落）+单请求 6 次指数退避（尊重 Retry-After）+**失败块
补扫轮**（主扫失败串行重试至多 4 轮，不再丢弃=字幕空洞根因；残余失败显著警告）；
**②导入视频显示不出来根因=叠加轨解码走 QMediaPlayer（WMF）不支持 FLV**——非主轨层
优先 mp4 代理（GLOBAL_MEDIA_SERVICE ffmpeg h264/aac 管线首次接上消费端；未就绪先发起
生成，下一次合成同步自动换上；5s manifest 记忆）；轨道层级机制实测完整（reorder 重写
z_index→active_video_clips 按 z 序→Qt 合成按序绘制，mpv 永远承载主轨最底层）；
**③自动剪口播气口**——studio_autocut（免模型能量 VAD 检出 ≥阈值静音+两侧缓冲，
源时间域检出经 sequence 映射时间轴，delete_timeline_range+ripple_cues 波纹删除，
EditSequenceCommand 可撤销）；剪辑面板新增卡片（静音阈值/缓冲/检测/预览/应用）；
**④⑤Premiere 式调参+Ultra Key/混合模式落 ADR-0005 设计**（效果模型/Qt 预览
色键+CompositionMode/ffmpeg 导出滤镜链/实施顺序），下轮实施。测试 6 新增+headed 6/6。

四十三轮（2026-09-05，用户八项反馈）：**①词库 chips 化**——下拉方案在用户环境"点开马上退出"
（headed 无法复现，疑 DPI/焦点）且截图实锤 6 项 4 空白（工程 glossary_ids 历史空串）→ 常驻
QCheckBox 网格+空项过滤+摘要带名字，无 popup 依赖；**②识别状态落"暂无字幕"卡**（用户点名
主视觉位）：阶段+mm:ss+取消+查看详细进度，运行中隐藏"识别字幕"主按钮，顶部芯片保留双落点；
**③查看详细进度**→跳主页识别进度页+"返回 Studio"（studio context 时显示）；**④取消反馈**
——`_cancel_run` 此前只写主页进度页控件（Studio 内零反馈=用户"点了没反应"），现
`set_recognition_cancelling()` 同步芯片/零态卡"正在安全取消"+隐藏取消按钮；**⑤窗口"自己关了"
定性**：17:40:00.886 走完整正常关闭流程（autosave clean 全链，非崩溃）——取消无反馈后用户
按 X/Alt+F4 确认了"任务仍在运行→是"；API 花时=MAI 36 块顺序 150s+本地 FireRed 时间轴，
17:36 日志实证 OpenRouter·mai-transcribe-2 调用正确（294 段证据返回）；**⑥API 项显示完整
`在线 ASR API（服务商 · 模型 id）`**（方案项带服务商）；**⑦变换框过大**=visualGraph 装置外扩
（overflow 上限 1.2）把选框撑到 ~3×→帽 0.22；阴影移动后消失**数据层排除**（Style 行+recipe
逐字段一致，KI-17 待用户工程取证渲染层）；**⑧换工程旧字幕残留**=卸载后迟到帧复活（publish
无媒体门）→`_media_attached=False` 拒收+`_close_project_session` 清 Qt 高级画布。测试 21
项（含 5 新）+headed 12/12 全绿；p68 四失败=HEAD 存量（stash 复现）。

四十二轮（2026-09-05，用户截图+本机日志五项反馈全闭环）：**①MAI"连接失败"404 根因**
=`models_url` 拿完整转写端点拼 `/v1/models`（`…/audio/transcriptions/v1/models`，截图逐字符
吻合；转写本身 55s 成功实证）→ 探测前先剥端点后缀（`/audio/transcriptions` 等 6 种）还原
挂载点；**②词库勾选后摘要永远"未选择"根因**=item flags 整体替换吞掉 `ItemIsSelectable` →
`activated` 永不发射（offscreen 探针实证：视图自动勾选但 activated=[]）→ 加回 selectable
（此时视图不自动勾选，手动翻转无双翻）；**③Studio 识别方案与主页 `plan_options()` 同源**
（补 省显存/仅转写/**API 转写**），高级配置每行"选择…"打开主页同款 `ModelPickerPanel`
二级弹窗（ModalHost 换内容+retain+`on_closed` 恢复一级）——API 服务商/配置/下载全可在
Studio 内完成；**④识别转后台**：点击开始即关弹窗，状态落左侧字幕列表常驻芯片
（阶段+mm:ss+取消按钮→`_cancel_run`），完成/失败/取消均有终态+失败弹任务通知；完成时
识别期间有编辑（autosave 代次对比）→重新加载/保留编辑二选（保留=final cue_delta 基线替换，
dispatch 记录一次性消费）；**⑤"在线API识别一直卡住"根因**=`_start_run` 预检 QMessageBox
被识别弹窗 ModalHost 盖住=隐形模态卡死+singleShot 异步拿不到失败 → Studio 路径同步调用
`_start_run`+`_run_block_reason` 捕获早退原因落芯片（弹窗已先关，警告框可见）。
15:00 的 filetrans ParseError 失败发生在旧 EXE（15:13 才 swap 4cf24ee），非四十一轮修复失效。
测试 15 新增全绿+相关回归除存量外全绿+headed 8/8（真窗口二级弹窗/词库真实点击/后台芯片）。

四十一轮（2026-09-05，用户真机实录三指令）：**①filetrans InvalidParameter.ParseError 根因**——
官方英文版 HTTP API 参数表核实：`enable_words` 根本不是本路线参数（词级 words **结果自动返回**）+
`input.context` 正确格式是数组 `[{role,content:[{type,text}]}]`（四十轮发的是错误结构）+ 工作台域名
`parameters` 必传（空也要 `{}` 否则"提交成功但识别失败"）——提交侧惰性校验 200 摸不到，全部在**任务级**
暴露→修=参数只留 `diarization_enabled`+context 数组格式+**任务级降级重试**（_FiletransTaskError 带
服务端 code；InvalidParameter* 才降级重提 context→diarization→minimal，硬失败立即抛不烧钱）；
**②预设地址换用户工作台域名**（llm-v4zdjopess7u3ohb.cn-beijing.maas…），settings 迁移存量旧 dashscope
默认值（自定义地址不动）；**③API 地址不再强制刷新**：`_apply_asr_preset_fields` 统一四处（工坊配置/
使用按钮/设置面板/弹窗切换）——已保存 provider 恢复保存值、未配置才填预设，弹窗记录打开时保存值切回即
恢复+URL tooltip。守护 16+回归 77 绿。

四十轮（2026-09-05，用户三指令全闭环）：**①转写风格可见性**——R39 把「转写风格」下拉加在设置页 ASR
面板，但用户实际找的是模型工坊→卡片「配置」打开的 **API 服务配置弹窗**（图一）→ 同源下拉加进弹窗
（保存回写设置面板）；**②下拉选中项置顶**——FramelessPopupCombo 新增 `selectedFirst` 属性
（showPopup 前把当前项移到第 0 行），应用于 API 服务（设置页+弹窗）与主力转写模型；**③OSS 临时音频
中转 + Qwen-Audio-3.0-ASR-Flash-Filetrans Provider**（用户完整规格）：`twobyteasr/temp_audio_storage.py`
（TemporaryAudioStorage 抽象+OssTemporaryStorage：oss2 AuthV4、key=`asr-temp/{YYYYMMDD}/{uuid}.{ext}`
不带本地文件名、V4 预签名 GET、test_connection 真实上传→GET→删除、cleanup_stale_objects >48h 每日一次）
+ preset `qwen_filetrans`（协议 `dashscope_filetrans`）：整段 WAV 上传→预签名 URL 可达性验证→提交
（X-DashScope-Async，enable_words+diarization_enabled，context→parameters 三级 400 降级）→轮询
（submit≠完成；每轮 poll 前查取消）→transcripts[].sentences[].words ms→s 复用 `_api_transcription_rows`
（speaker_id 继承/说话人强制分行全继承三十八轮语义）→**try/finally 删除临时对象（成功/失败/取消都删，
取消还尽力 cancel 云端任务）**；OSS 凭据 DPAPI（OSS_ACCESS_KEY_ID/SECRET，env 回退），settings 只存
非密钥字段（默认按用户实例预填 cn-hangzhou/2byte/asr-temp//86400/自动删）；配置弹窗 OSS 分组框
（filetrans 选中才显示）+「测试 OSS 连接」；日志红线：预签名 query 只能 `?[REDACTED]`、Secret/Key
绝不出现；主力缓存签名 bump vad_10s_v3+protocol。守护 13（用户 10 场景全覆盖）+回归 91 绿；
agy 视觉评审 86/100 四扣分项（地址截断/阶梯错位/空白/占位）修复后复审 10/9.8/10/10/9.8。

三十九轮（2026-09-05，用户两指令）：**①转写风格选项**——设置页「转写风格」下拉（清爽 clean 默认|
逐字 verbatim）：OpenRouter MAI 通道映射官方 `modelOptions.transcribeStyle`（**官方默认 verbatim→clean
必须显式传**，经 provider.options.azure 转发），verbatim 时本地孤立语气词保留不再省略；400 降级链扩
四步（撤粒度→撤 verbose→撤 provider）；**②Qwen-Audio-3.0-ASR 检查**（官方 API 参考）：同步协议响应
**无时间戳无 speaker**（asr_options 仅 language/enable_itn），字级只在异步 filetrans（enable_words，
**要求公网 file_url**——本地不适用）→ 删请求体中文档外 enable_lid；字级+说话人需求由 MAI 通道满足。
守护 9+回归 111 绿。

三十八轮（2026-09-05，用户三指令全闭环）：**①主页「选择主力转写模型」弹窗点"配置"无反应=
ModelPickerPanel 漏接卡片 `api_configure_requested` 信号**（工坊页有接弹窗没有）→ 转发修复；
**②旧 openrouter multipart 通道删除**（用户验证字级可用）：preset+工坊卡移除，settings 加载器
迁移存量 provider→openrouter_word；**③diarization 说话人轨全链**：parser 完整保留 speaker
（S 命名 file-local）+word speaker 缺失按所处 segment 继承+**行/段按 speaker 强制切分（零间隙
也切、行内绝不混人）**+`build_alternate_primary_segments` 经 SpeakerIdentityResolver 缝隙携带
speaker_id（预留 embedding 身份映射，不做自动推断）；说话人面板新增 显示/隐藏（成片/导出/高保真
预览三 chokepoint 过滤）、试听代表性语音、设为主播（★唯一可撤销）、仅保留此说话人；编辑器保留
可见。守护 11+回归 120 绿；LIVE 近似字幕带未过滤记 KI-16。

三十七轮（2026-09-05，用户指路 OpenRouter 官方 JSON 格式）：**新增"OpenRouter·字级"API 通道
（完全 opt-in，不换默认）**——按官方 STT 文档用 JSON `input_audio`（base64 wav）+
`response_format=verbose_json`+`timestamp_granularities=["segment","word"]`+Azure diarization
请求 MAI-Transcribe-2，响应顶层 `words:[{word,start,end}]` 字级时间戳直通 tokens→WordUnit→
断句按真字时切（三十五轮解析器已兼容 word 键）；400 降级链（撤粒度→撤 verbose→plain json）；
协议白名单四处+工坊新卡 `mai_transcribe_2_word`；FireRedVAD 切块与静音兜底不变。守护 8 项+
回归 155 绿。

三十六轮（2026-09-05，用户两反馈+人工核验 SRT 对照全闭环）：**①"API 字幕依旧大延迟"根因
（增量 manifest 实证）=增量层把整块 45s 当"语音区间"传入 → 25s 硬切缝落在连续语流中间，
而 MAI 的 segment 粒度是"大停顿"级——21 句话共享 0→25.2 一个时间戳，下游匀速平铺+断句重摊
→ 句首最多偏 +8s、数字串烧、"150"切缝重复**→ 修：API 主力退出增量改全量路径（先 FireRedVAD
真实区间再切块）+ `QWEN_ASR_API_CHUNK_SECONDS=10.0` 短块 + **切分缝不互 pad** + **gap>1s
区间不合并**（静音不摊进字幕）；缓存签名 bump `vad_10s_v2`；**②识别完成后「压制字幕视频」
直达导出对话框**→ 改落 Studio 编辑区（mode=edit），导出从工作台内发起。守护 8 项+API 链回归
99 绿（round31 renderer_restore 为 HEAD 闪断、module_layout 2760 行为 HEAD 存量）。

三十五轮（2026-09-05，用户截图三条反馈全闭环）：**①"没用 Qwen 却显示 qwenapi"=API 调用链五处
硬编码 "Qwen" 文案**（短块警告/整轮失败信息/复核阶段标签 "Qwen3-ASR 局部复核"/复核完成日志/
校验错误"请填写 DashScope API Key"）→ 全部改走 `asr_api_display`（服务商·模型）或按 provider；
**②"文字复核没选模型却在跑"=默认设置 `qwen_asr_backend="api"`**（开箱即用 API 复核，设置页
只显示泛称"API"）→ 文案点名服务商消除歧义（默认值本身未动）；**③"MAI-Transcribe-2 时间戳
不准、字幕 ~3s 延迟"=调用侧丢弃了模型时间戳**——转写协议发 `response_format=json` 只拿纯文本，
每块（≤25s）整段一条 cue（边界=VAD 块±0.2s），下游 `_distributed_words` 按字数**匀速平铺**，
真实语速 vs 匀速假设在块中段累积到秒级 → 改 `verbose_json`（400 同轮降级 json）：**段级时间戳
展开多行 reference+words 作 tokens 直通 WordUnit**；空文本=合法无人声块不再重试报错；主力路径
失败透传；429 追加限流提示；增量 manifest/primary 缓存签名 bump `api_timing=verbose_json_v1`。
round35 守护 9 项+API 链回归 51 绿+pipeline/UI 层分文件回归（存量失败 4 例 stash 复现=HEAD
已有：accuracy_consensus×2/module_layout subtitle_core 2760 行/provider_transport×1）。

三十四轮（2026-09-05，用户任务报告+截图四项全闭环）：**①工坊点"使用/取消使用"依旧无反应=
API 浏览视角（role="api"）点击链落进三角色字典 KeyError 被 Qt 吞掉**→三处映射 api→primary
（取消使用=primary→none）；**②配置后无法再改 key**→API 卡「配置」按钮+详情「配置密钥与接口」
按钮（本地卡隐藏）→`_open_api_key_dialog_for_preset` 总是弹窗；**③转写日志硬编码
"Qwen ASR API"**→`asr_api_display`（服务商·模型）；**④整轮失败"最终字幕超过硬性长度/时长
上限"**（任务报告实证 2字/5.05s×6 条 raise）=短字幕继承长段时间→改**截断到 5s+告警**
（字数超限/空段仍硬失败；坑：截断阈值不能带 +0.05 容差——浮点 5.05>5.05 为 False 漏网）。
round34 守护 4 项+回归 44 绿+R32/R33 headed 复跑全过；EXE 重建直接入位 dist。

三十三轮（2026-09-04，用户五截图九项反馈全闭环）：**401/重复弹窗/"没反应"同一根因——key
保存一直按 `save_api_key_for(provider)` 分存，读取（运行时/工坊×3/弹窗/主页）全走
`resolve_api_key("qwen_asr")` legacy 桶**：切 OpenRouter 运行时带旧 DashScope key（HTTP 401
×7 实证）、工坊状态永远"configure"（每次点使用都弹 key 窗）→ 新 `read_asr_api_key(provider,
url)` 统一五处读取（dashscope 留 legacy 回填，其余不回退防串 key）。**九修**：①已存 key 点
"使用"不再弹窗（直接保存+刷工坊+状态行反馈）；②key 弹窗重做（预填已存 key+Password 掩码+
显示/隐藏+切服务商联动+masked 占位）；③「测试连接」按钮（/v1/models 验证；DashScope 提示
不支持列表）；④MAI 微软图标（fa5b.microsoft+实心蓝底——icon_background 字段此前从未被
消费）+默认 id=`microsoft/mai-transcribe-2`；⑤「API转写」识别方案（primary/review=api，
timeline=off=API 块边界接管时间轴）；⑥当前 API 三处可见（api tab 副标题完整 id/组合卡+主页
短形态+两行折行）；⑦详情面板 api 视角选中态（role="api" 此前只查复核后端永不 selected）；
⑧persist 缺 key 校验按当前服务商读 scoped；⑨词库定性=主页全局记忆/游戏名绑定显示，实际
run `enabled_glossary_ids=[]` 不带词库（chips 显示与实际生效差异记已知项）。round33 守护 6
项+回归 103 绿+headed 5/5+agy 三轮 6.5→7.7→**9.5/10**。**EXE 已重建入位 dist（39e6682，
1343.0MB/15637 文件，staging 增量 121s+argv 开 webTheme 工程 120s 冒烟缓存 713.3MB 稳定+
干净退出+frozen identity 复核+swap 后 18s 冷启动复验）**。

三十二轮（2026-09-04，用户两项诉求全闭环）：**模型工坊"在线 API"tab 点开完全空白的根因=
`_model_roles()` 只从能力推导 primary/timeline/review、永不产生 "api"**，而 API 卡因
ASR_TEXT 能力反而混进主力转写/文字复核 tab（对 16 模型求值实证）→ 新增
`_browser_groups()`（部署模式分组：API 卡专属"在线 API"tab、角色 tab 只放本地；
`_model_roles` 保持能力语义供角色 picker 继续可选 API）。**新增两个在线 API 转写**：
MAI-Transcribe-2（默认 preset=openrouter 复用 OpenAI multipart 协议；Azure 为独立
preset+**新协议 azure_transcription**——api-key 头、URL 必带 api-version 查询
（validate_transport_url 新增 allow_query 门）、不发 model 字段）与
Qwen-Audio-3.0-ASR-Flash（preset=dashscope_qwen_audio，复用 dashscope_multimodal，
模型 id 可改）；三处协议白名单同步；工坊卡片/顺序/参考指数/设置下拉/密钥对话框全链
自动带出。agy 评审两轮 7.8→**9.1/10**（修掉 API 徽章"在线 · API"挤成"线 · A"→短词
"在线"；长名两行折行完整显示+ElideLabel showEvent 重算陈旧省略号）。round32 守护
6 项+workshop 相关回归分批 120 绿+headed 8/8；test_security_boundaries 1 失败=HEAD
存量（stash 复现）。**EXE 已重建入位 dist（bc54a50，1343.0MB/15636 文件，staging 增量
130s+argv 开 webTheme 工程 120s 冒烟缓存 698.2MB 稳定+干净退出+frozen identity 复核+
swap 后 18s 冷启动复验；sensevoice_worker 双位随包）**。

三十一轮（2026-09-04，用户四截图七项反馈全闭环；三十轮剪辑对位用户已确认无问题 ✅）：
**①SenseVoice"识别失败"=EXE frozen 宿主无 torch/funasr，进程内加载 ImportError 被
`transcribe_qwen_reference` 吞成空结果**（"30 秒准备"=增量 pass 空跑）→ 新增
`sensevoice_worker.py` frozen 子进程路由（main venv 一次进程跑完全部块，真模型冒烟
装载 2.28s/RTF 0.068）+主力路径异常透传；**②识别词库 UI**=复选行被 ModalHost 高度
钳制压成像素切片+全局记忆默认勾选 → 可勾选下拉+默认不选+setModel 后维持 -1；
**③Qwen3"识别完字幕全消失"=快速分析模式设计上 final delta 用磁盘旧 cues 清空流式
provisional**（管线其实产出 438 条带时间轴 cue 只进 TXT）→ 分析稿最终 cue 留在工程
（无正式字幕时；正式识别仍整体替换）+**45s 增量片强制 ≤25s 切分**（一条 40s/48 字
巨型 cue 根因；字级时间戳需未下载的 ForcedAligner，已记下一步）；**④剪辑面板**"设置
点击无效/太显眼/收起只剩分析录播"→ 候选区常驻（空态分隔+占位）+唯一低显眼「分析设置」
折叠钮；**⑤证据"弹幕高峰"一字一行**=LLM 返回字符串被 `[str(item) for item in str]`
拆成单字列表再 `[:3]` 截断 → 四层矫正（analyzer/validate/from_dict/卡片）；
**⑥"为什么值得剪"内容 13px 白字**；**⑦FLV 新建字幕不显示**=hideEvent 撤销所有权+
window_activity 在页面隐藏窗口期提交 NONE，暂停态无 playhead 事件自愈=永久隐身 →
`_ensure_renderer_when_visible`（隐藏期不裁决，可见后重算；studio-open.log 21:18:53
完整序列实证+FLV 真机 hide/show 恢复实证；mpv/libass 本身正常）。测试 round31 新增
6+headed 9/9+agy 三轮 6.0→8.3→**9.2/10**（含真 bug 抓取）；回归 129+ 绿（存量失败
KI 已录）。**EXE 待重建**（sensevoice_worker 随包）。

三十轮（2026-09-04，用户"剪辑做好"两项实录全闭环，**用户已确认长视频对位无问题**）：**"剪掉前 55 分钟剩下的 5 分钟
却是素材 0~5 分"与"剪头后无法播放/循环/跳结尾卡顿"同一根因族——mpv 画布时钟是源时间域，
`_refresh_edit_playback_state` 却把画布时长 override 成时间轴总长**，于是剪头后（保留源
55-60min 铺在 5min 时间轴）：一切对源 55min 的 seek 被 `_clamp_position` 钳到 ≤5min（mpv
永远进不了保留段，被越界自动 seek 反复推回=乒乓在源 0~5min 区域=用户看到的错位内容），
且源位置 55min 被钳到 5min=假时长 → 每拍误判 EOF（播头冻结结尾/停发位置）＋EOF 重播
`seek(0.0)` 是源域 0（已删区）加剧追逐。七修：①mapped 序列画布 override 清零+时长回
源时长（线性维持原状）；②EOF 重播走 `_seek(0)`（时间轴 0→首保留段）；③mpv 越过末段
source_out → 暂停+EOF+播头钉时间轴末（不再播删除尾段）；④工程打开 restore_seconds 经
timeline→source 映射（新 helper `restore_source_seconds`）；⑤`_jump` 路线预热时间域修正；
⑥**`MpvCanvas.seek` 主轨下用源目标种子 seek 门控**（原 project ms 种子让 ack 门把源域
观测拒收满 2500ms=播头冻结后突跳，headed 实测 rate 1040ms/s 假速率）；⑦pending 显示
分支把源域 seek 目标映射回时间轴（原会闪现源毫秒，headed 实测 backward 35102ms）。
headed（真 mpv+合成 60s 视频音轨）**24/24**：剪头 30s→mpv 落源 30.00/播头 0、播放全程
源位置 ≥29.0 不进删除区、播头单调+1.02x 实时率、timeline seek 15s→源 45.00、末尾播头
精确停 30000、EOF 重播回源 30.00、中段删除跨切点源 40→45 桥接且播头连续（backward
≤183ms）、保存重开恢复映射位置。单测新增 9 项+回归 164 项绿（1 存量失败 KI 已录+组合
teardown 127 为 HEAD 同款）。**EXE 已重建入位 dist（5dce367，1342.9MB/15631 文件，staging
增量 149s+argv 开 webTheme 工程跑满 120s 冒烟（缓存 482.3MB 稳定=主题内容未变全量命中，
无半成品）+干净退出+frozen identity 复核+swap 后 18s 冷启动复验）**。待用户真机验证。

二十九轮（2026-09-04，用户六项反馈全闭环）：**剪辑候选判断依据升级**——旧逻辑有弹幕时只看
密度峰（安静精彩段永不召回+一个长事件碎成几十个 30s 重复候选+600s 上限）。新召回=
**弹幕信号聚类（gap≤60s 合一，25 分钟弧=1 个候选 span 1596s）+ 字幕语义双路召回（弹幕
模式下也跑，"观众默默看"靠台词强情绪/转折召回）+ 低量高质弹幕准入（reaction≥5）**；均匀
弹幕流不再伪造 top-window 候选（XML-only 兜底移到全空时）。**NMS 增加 gap-merge**（近邻
重复合并/独立事件不误并）。**上限 600→3600s**+min/max 联动；LLM prompt 支持长事件完整
范围+长窗口跨段采样 transcript。**"为什么值得剪"重做**：白话证据行（"弹幕高峰 N 段共 X 条，
最热时约为平时的 Y 倍/观众在笑/在惊叹/在说"）默认可见+去重、时钟带时长、标题 18 字标点
断句、理由一行+证据分行。**分析完自动收起**（根因=`_refresh_data_mode` 每次 flush 无条件
setVisible(True) 叠回设置区→`_apply_stage` 统一舞台可见性，候选页隐藏设置残留）。**分析
服务/模型可选**（QSettings 偏好+调用点 deepcopy 覆写，全局 settings 不污染）；LLM 回退
原因显式显示。测试 13 新增全绿+回归=HEAD 基线（p63 两项存量失败=KI-15）；headed 12/12；
**agy 五轮评审 4.8→9.1/10 可交付**。待用户真机验证+EXE 重建。

二十八轮（2026-09-04，用户八项反馈全闭环）：**①入场连闪**=调度器每 tick 换 snapshot 对象
重复 configure→同 cue+stable_hash 幂等保活（探针 175ms 内 3 次 SLOW_PUBLISH 归零）。
**②下一条普通字幕消失**=双根因（NATIVE 门用选中耦合 `cue_inside` 而非播头
`audio_cue_inside`+清场后迟到帧复活 overlay 饿死 libass 恢复）→改门+**web-live overlay
会话门**（REMOVE 关会话/迟到帧拒发），探针实证 subvis False→True 恢复。**③Antigravity
"登录失败"实为 CLI 拒收**：模型名 -high/-low 后缀与 --effort 冲突→后缀在时省略
--effort（待用户真机复验）。**④Grok 默认最高推理**。**⑤死亡搁浅重制**：金版 chiral-port
退役→**strand-timefall**（枪灰+黑流体主调、BT 黑手印接生、十装置、金色核算 ≈1.1%＜5%）
agy 子代理三轮迭代 **9.1/10 PASS**，`Strand_Timefall.2byte-theme` 已导出桌面取代旧档；
修掉用户导出档案畸形 `</i>`。**⑥美学增强**：契约新增 H 色彩比例铁律 70/25/5+I 质感优先
于发光+B 辉光克制律（≤2 处），死亡搁浅 UI 语言研究落盘
`.agents/skills/subtitle-theme-aesthetics`。**⑦AI 调整 UI v2**：输入框多行 84-150px+
两行占位提示、卡片占满工具栏高度（agy 8.0 PASS；恢复按钮在折叠线下记 nit）。
**⑧agy 子代理模式**入 Skill（视觉循环可派发后台并行改码）。**截图评审竞态教训**：
面板截图存在 show-后-被折叠竞态，agy 会在无面板截图上按提示词脑补细节=假阴性，
grab 脚本必须 re-show+断言 isVisible。组合测试 52+83/83 存量绿；EXE 已重建入位 dist
（5c56c60，1342.9MB/380 源文件，120s 冒烟缓存 139.8MB 稳定+干净退出+swap 后 18s 复验）。

CLI 登录态管线全覆盖轮（2026-09-04，用户三项实录）：**"识别快结束才报缺 API 密钥"与
"Grok/Gemini 登录无法 AI 断句"同一根因**——联网全局术语表决（domain_terms，识别收尾执行）
仍是无条件 HTTP `validate_endpoint`，登录用户在此整轮作废，而 t=0 预检只校验 CLI 会话
（通过）→ 漏网点补上 broker 分派（与 polish/断句同构）；**断句二轮校验同病**（静默跳过
质量门）→ 同款分派；**DeepSeek 预设刷新模型拉到 grok4.6**＝`EndpointEditor._provider_settings`
裸平铺 dict 缺 `ai_service`，group 编辑器回落默认 `grok_account` → 改为 `_cli_settings`
同款"live settings+activate_ai_service"覆盖层。管线 LLM 调用点分派清单入
`docs/architecture/recognition.md` 不变量。守护测试 7 项新增+预检/发现/配置/召回回归 100+ 绿
（存量 KI-71 失败 stash 对照确认与本轮无关）。**待用户真机验证（Grok/Gemini 登录跑完识别+
断句二轮生效+DeepSeek 预设模型列表正确）**——修复已随二十七轮 EXE（a2c7023）入位 dist。

第二十五轮（2026-09-04，用户实测新 EXE 六项反馈）：**死亡搁浅主题"字都不见"＝AI 生成 CSS 少一个
右括号**——未闭合 `calc(` 把 `animation` 声明整段吞掉、字永远 opacity:0（补一个括号即完整动画，
探针实证）→ 生成期新增 **CSS 括号配对硬门**+契约条款；**特效帧静止卡屏/压住其它字幕/普通字幕
重叠**＝33ms 发布门控丢尾帧（出场清屏帧不落地）+ `_stop_web_live_preview` 残留状态让旧帧
"复活" + mpv 位置失联时 provider 误判出界致 worker 反复死亡（边沿触发调度无重建）→ 门控改
**trailing-flush**、停止时清全部残留、**位置失联回退 UI 播头驱动**、新增**水平触发看门狗**
（1.5s 周期重排）；**全程镜像**＝冷启动 bundle 撞超时熔断+被停 worker 持页锁 → 启动后台
warm+超时回落 45s+停机检查；**V1/V2 图标 hover 消失**＝GUI 被 30fps QImage 解码饿死 →
**解码移 worker 线程**；录制推流偶发长静默（KI-14 未定位）加**吞吐看门狗+逐帧拉取两级兜底**。
测试基建换合成工程（realproj 媒体失联+autosave 污染）。headed **R25 6/6+R24 19/19**、
单测新增 4 项+回归全绿。

特效字幕条带预渲染轮（2026-09-04，用户六项实测反馈全闭环）：播放模型从"页面自由播放+漂移
重同步"改为**条带预渲染回放**——主题+文案+时长确定后录制线程用 live 页（everyNthFrame=1、
1x 速率）把完整动画录成帧序列（`WebStripStore` 512MB LRU），此后一切播放都从条带按播头
bisect 取帧：**暂停=精确冻结、seek/倒放/任意倍速即查即得、每次播放逐帧一致、条带完成后
完全不依赖 Chromium 存活**。六项根因：①暂停仍播=自由播放模型+单 live 页被演示带泵互踩
（页战争）；②1s 动画重复 3 次=WAAPI `play()` 对 finished 动画回卷到 0 重播（endTime 钳制
修复）+生成期无时间轴硬门（新三硬门：文字层禁 infinite/.wt-cue 慢周期≥2.5s/CUE_CSS 必须
锚定 var(--wt-dur)）；③长播静止帧=node idle 定时器不被 live 流量续期 300s 自杀+页战争；
④应用范围后消失=冷 cue 预热空窗（现 LIVE 镜像垫底+范围套用即触发条带预热+迟到 exited
防御）；⑤卡顿=漂移重同步+跨 cue 整页重载（条带后 cue 切换即查即得）；⑥Balatro 金样例按
用户 Grok 草稿重建八物件+全套入出场编排（agy 复审 8.7/10、出场清空 0 残留像素、可读性
9/10）。headed **R24 19/19+R19 10/10**、新测试 14 项+相关回归 100+ 全绿、p25 hub 存量
失败顺手修（round15 信号白名单）。

剃刀/合并追加轮 2（2026-09-03，用户二轮实测两项反馈）：①**预览切点≠实际切点的残留根因=预览与提交各自
独立推导**——release 重新 `_snap_time` 一次、controller `split_at` 再 snap 一次，snap（尤其波形
静音吸附）不幂等，两遍可差几 ms，跨过 `round(len×ratio)` 字符舍入边界即多一字/少一字；根治为
**预览是唯一提交源**：release 直接发射 `_razor_preview()` 的 split_ms（与屏幕所见同值同刻），
`split_at` 删二次 snap，新增"发射 ms===最后预览值"不变量测试（含吸附场景）。②**长字幕预览卡
省略号截断**：卡改为随最长行增长（520~面板宽-24）超出即 TextWordWrap 多行完整显示，行条目
改"标签芯片+meta 小字/整宽换行文本"布局，合并卡同样受益。headed **25/25**（新增长字幕换行+
卡宽≤面板）、agy **9.5/10**（文字完整无省略号）、测试 20 项全绿、回归与 HEAD 基线一致。

剃刀/合并响应性轮追加轮（2026-09-03 用户实测首轮 EXE 六项反馈全闭环）：①**悬停预览移除**
（上轮把 hover tooltip 升级成了悬停预览，与用户"按住才预览"预期相反）——预览只在按住拖动时
绘制；②**半块演示移除**（"看起来已切开"易误会+短字幕整块消失）——拖动期间原字幕块保持
完整，只画全高切线+预览卡，切开后显示真实结果；③**剃刀按下放宽到空白处**（锚定时间最近
cue）+拖动跨字幕动态重锚+松开在空白也能切；④**快捷键设置窗口打不开=存量 bug**（
`self.table.verticalHeader()` 在 table 创建前调用，2026-09-02 主题轮引入顺序错误）已修；
⑤**合并工具默认键 M→B**（用户指定；对话框坏期间无法自定义，存量 "M" 一律迁移）；⑥
**预览与实际切割差一字根因**=release 在拖动距离<startDragDistance 时回退按下位置而预览
显示最后位置——release 无条件用最后预览位置修复。headed 23/23（含 devicePixelRatio
探针修正）、agy 9.5/10、新测试 18 项+回归绿（与 HEAD 基线一致）。性能修复（~13-30ms
操作）与 Ctrl+Z/波纹合并用户确认无问题。

Studio 剃刀/合并响应性轮（2026-09-03，用户"切分/合并/撤销 1-2 秒全界面冻结+未响应"实录驱动）。
基准锁定双根因（真实工程 s4前瞻 976 cue 实测）：**主根因=编辑后 350ms 定时器的 QC 全量重扫
1311-1342ms/次**（每 cue 5 路×129 字证据的 difflib 窗口对比；合成数据 38ms 所以此前基准低估）；
**次根因=ReplaceCuesCommand 命令链 4-6 次全量 cue deepcopy**（同步 60-113ms，undo 同价）。
四层修复：① QC 证据时间桶索引 + TerminologyRule 接缓存 + ≤64 受集小编辑路由
`analyze_incremental`（±2 邻域）+ 风险缓存按 cue 增量更新（延迟链 1300→~15ms）；
② `SpliceCuesCommand` 稀疏命令（只拷贝受影响 cue，`snapshot_cues=False` 预校验事务），
split/merge/delete/add 退化形态自动回退全量路径（同步 60-113→~13ms，undo 同）；③ 剃刀改
**按住拖动实时大预览**：全高橙色切线+轨道双半块（防重影）+大号预览卡（前段/后段文本/字数/
时长），松开提交，`studio_timing.resolve_split` 保证预览=结果；④ 合并改**点选锚点+拖动定向**，
去掉"默认吸收播放头处旧选中"误合并（回归锁定），Shift+Q/W 波纹合并（选区落合并结果可连按）。
最终 headed 实测 split 25/2ms、merge 22/2ms、undo 30/2ms（原 1.3s+）；`verify_razor_merge_headed.py`
16/16、agy 视觉 9/10（重影修复后）、新测试 14 项+相关回归绿；4 项失败为 HEAD 存量（stash
对照实证，KI-11 补录）。用户"可给 10GB"的内存预算未动用——冗余拷贝消除后 undo 栈反而瘦身。

识别召回质量轮（2026-09-03，s4前瞻 31 分钟三人对话实录驱动）。用户四大不满全部落到
可证实根因并修复：① **断句不符合自然语句**——断句批次 5000 字/45s 超时在 CLI 账号会话
传输下连环超时（同传输 polish 实测 136s 仍成功），3 次即熔断 30s，4 路并发连锁击穿
→ **9/13 批次回退本地**。修：批次 10 条/1800 字 + timeout 45→120s + timeout 不再计入
熔断。② **"1 秒几十字"与时间轴错乱**——MOSS 同说话人"长段文本部分包含相邻短段"的
重复段（当单 7 对）逃过全有全无去重 → 下游同说话人 cue 碰撞被 normalize 推成 0.35s
阶梯串（最高 42.9 字/秒、整段文字出现两次）。修：`_strip_partial_duplicate_covers`
（LCS≥6 连续字+时间邻近校验，真实数据重复对 7→0、唯一文字守恒）+ normalize 阅读率
护栏（字数/12 字每秒最短时长）。③ **识别记录页不跟随主题**——静态 HISTORY_QSS 无
retheme；修：build_history_page_qss + 28 字面量 token 映射 + refresh_theme_palette
（slate 像素实测 41,52,58）。④ 速度：断句雪崩浪费消除（超时重试+回退 ~90-150s），
重跑不再作废。缓存版本 firered_primary 11 / timing-v10 / group-v58（旧缓存不带病命中）。
新守护测试 9 项（真实形态三案例）+ 分文件回归绿；module_layout 仅剩 KI-11 已记录的
subtitle_core 行数存量超门（2712→2728）。

识别管线轮（2026-09-03 深夜，用户 30 分钟转写作废实录驱动）：**Grok 登陆用户必然在
阶段 8 失败**——polish 只会 HTTP `post_chat_completion`，而 grok_cli 传输从未在管线侧
接通（断句早已走 `provider_for_stage`）。四修落地：① polish 接入 provider broker
（CLI/HTTP 分派，与断句同构，HTTP 行为不变）；② `check_runtime` 末尾云端预检——缺密钥/
未登录 t=0 抛可行动错误（"完成登录或改选 DeepSeek"），不再 30 分钟后作废；③ 三路仲裁
热点提速——`phonetic_text` LRU + 共识跨度/全句音串按值缓存（投票按槽位不可去重），
8 分钟静默期→秒级，附进度输出；④ torch 探测防挂死（手动 pump+超时杀树+有界 join，
根治 communicate 排空永久阻塞）。外加：重试失败项识别配置类失败并引导打开 AI 面板。
新守护测试 13 项 + 回归套件绿；存量失败 1 项入 KI-11。

第二十三轮（换绑+双模式+motion）：**冻结根因=provider 闭包绑死 cue**——跨 cue 必出界
自毁→每条 cue 整页重载（间隙无帧）。修为动态换绑（出界先解析播头处新 web cue 换绑；
worker 跨相邻 cue 存活，换字快路径全程生效）。**效果范围双模式**（用户点名）：AI 面板
下拉——特效字幕（元素集中字幕带，默认）/动效丰富视频画面（全画面大出入场）。**motion
联动条款**：入场/出场必须与装置物理联动（拉杆下压→卷轴狂转→字幕砸出…），禁止"底板
上移弹入+逐字左→右弹"套路。22 轮丰富度门已被用户真实主题实证（卷轴/筹码/拉杆/跑马灯/
铃铛/光扫全实现）。round23 单测 3+回归 65 绿、headed 8/8。第二十二轮（换字+硬门）：**入场丢帧根因=换 cue 整页重载 1-2s** → 换字快速路径
（页面内嵌模板+__2byteSetCue+live_text 协议+worker 主题键/文案分离）——**cue 切换
首帧 0.56s**（=用户要的"已完成片段即时可播"）；**承诺核验管不了"写太少"**（agy 实锤
只剩灯珠）→ 丰富度硬门（≥4 具体物件+≥2 infinite 持续动效）；**透明规则被泛化到字幕
框** → 框结实度硬门（plate 类 alpha<0.55 拒收，玻璃需点名）+prompt 透明分治（舞台透/
主体实）。headed 8/8+回归 77 绿。第二十二轮（换字+硬门）：**入场丢帧根因=换 cue 整页重载 1-2s** → 换字快速路径
（内嵌模板+__2byteSetCue+live_text+主题键/文案分离）——**cue 切换首帧 0.56s**（=用户
要的"已完成片段即时可播"）；**承诺核验管不了"写太少"**（agy 实锤只剩灯珠）→ 丰富度
硬门（≥4 具体物件+≥2 infinite 持续动效）；**透明规则被泛化到字幕框** → 框结实度硬门
（plate 类 alpha<0.55 拒收，玻璃需点名）+prompt 透明分治（舞台透/主体实）。
headed 8/8+回归 77 绿。第二十一轮（透明+自愈+机械化）：**白背景三层根因**（screencast 未持久透明 override/
主题自刷不透明舞台/暂停种子帧与推帧 alpha 不一致=闪烁）→ 持久 override+生成期不透明
舞台拒收+播放态 alpha 回归锁（worst 0.005）；**冻帧四源**（Animation.ready 永不结算挂
死/推帧流停滞/暂停拖动不重发/exited 后被 PREPARING 早退拦死不重建）→ ready 60ms 封顶
+1.2s 停滞看门狗+暂停目标变化即重发+接管分支上移（重播 15/15）；**承诺清单机械化**
（CONCEPT 类名标注→与 HTML 逐一核验，缺一拒收；生成期硬门不追溯存量）。headed 7/7、
回归 71 项绿。第二十轮（fps+自由度+自愈）：**卡顿根因=CDP 截图天花板（80-135ms/帧）**→ screencast
推帧管线（合成器主动推帧实测 59.9fps；`__2bytePlay` 同步后自由播放+漂移重同步+暂停
种子帧）——headed **21fps 稳态（原 5-10）**；**重播退化根因=泵熔断无自愈**→ live 消息
抢占 still 预热+首败重载重试+3s 看门狗——**重播 15/15 保持全主题**；**出场残留**→
span+400ms 空帧落地+exited 信号隐藏画布；**点名物件缺失根因=Grok 富创意首版被
`var(--wt-color` 子串硬检查拒收→重试保守化**（复现实证）→ --wt-color 不再强制+重试
保创意+CONCEPT=承诺清单+预算翻倍+拒收历史不清空——**Grok 曾被拒首版现直接过校验**。
headed 6/6、回归 91 项绿。

第十九轮（视频层真身实时化）：**"特效字幕只有字体颜色描边"根因=视频层稳态是 LIVE
镜像**——renderStill 0.5-2s/帧追不上播放，fidelity 只在暂停落位瞬间闪现（mpv.log
overlay-add 个位数次+位图解码实证）。**Live Web Preview**：node service 常驻
Chromium 页面（live_set/live_frame 协议，CDP 截图复刻 remotion 参数形态），
LiveWebPreviewWorker 泵按播头取帧（~100ms/帧≈10fps）——**播放/暂停/拖动全程显示
HTML 真身**（含背景框/粒子/入场出场动画），headed 实证播放期 11/11 采样全真身；
演示带（AI 面板+工坊）同步切 live（首帧 <2s、零批量渲染）。**阴影闪烁根治**：
sub-visibility true→30ms→false 抖动（seek 双路径评估差）→ 画布层 150ms 消抖吞掉。
**反克隆契约**：删"参照 DOOM95 金样例"（三连生成被照抄实证）→ 用户描述唯一蓝图+
方向库+连续相同=失败；`{{words}}` 嵌套 .wt-w 直接拒收（糊字根因）+粒子起点不压字
（黄方块根因）。round19 单测 6+回归 99 项绿、headed 10/10、视觉终审 9/10。

第十八轮（AI 字幕真身视觉+工坊）：**"暗底黑字/字体渐变从没生效"三层根因**——工程外观
无条件覆盖主题 token + TSX 剥引号强拼 sans-serif + 契约无主题自带外观通道（且渐变字叠
text-shadow 在 Chromium 会黑字）。**theme-first appearance**：主题自带字体栈/字色/描边
逐键优先、快照补缺，预览/导出/演示带/档案/镜像五路全改；内置 **DOOM95 HUD** 重制
（俐方体11号像素字+枪灰渐变+红点泼溅+绿色 CRT HUD 框，agy 9/10）；AI 契约升十节
（===APPEARANCE===必写+像素字体指引）。**AI 字幕工坊**（新 UI，区别于文字工具）：
对话式二修+真实演示带+范围套用+档案，三入口（视频画布双击/W4 卡/AI 面板）；顺带修复
**W4 卡从未真机可见**的真 bug（挂在 I3 后整卡隐藏无 reveal 的"复杂视觉效果"卡里，
round16 的 isHidden 谓词+隐藏 grab 双重掩盖）。round18 单测 6+回归 89+17 绿、
headed 12/12（真身像素分析 green 22%/亮字/红溅）、agy 工坊 9.5/10。

第十七轮（压制提速+预览高清+审美）：**"剩余2秒等十分钟"**=Remotion 自报 time remaining
失真——ETA 改为实测吞吐自算；**压制分段并行**：只渲染字幕活动窗（138s 工程 4145→3060
帧）+ 每段独立 remotion 进程（≤4 路并行+段级缓存）+ 多段 setpts/enable overlay 链合成，
真实工程 e2e 全链 36.2s（段缓存命中）、agy 读图确认 cue 帧有字幕/gap 帧无残留。
**演示带 30fps 高清**：72 帧 8 帧一批渐进（首帧 4.3s）、min 300×190、占位文改
「字幕预览ABC123」；**播放网格加密**（入/出场 10fps+持住 5fps，原"1 秒一帧"根因=
尾部稀疏采样）；**审美硬清单**：背景粒子≥6/光扫带/渐变字/径向光晕四项拒收条款 +
Doom95 复古像素参照 + GSAP/Three.js/Shotcraft 编排参照。11+12+46 项测试绿、headed 9/9。

第十六轮（特效字幕真身接管）：**应用后视频层只看到描边颜色**的根因=web 主题真身帧被
第十六轮（特效字幕真身接管）：**应用后视频层只看到描边颜色**的根因=web 主题真身帧被
native-mirror 的几何 parity 门拒收（用户日志 bbox_center_delta=0.317 ×cue17/18）——
web 主题 LIVE 只是占位镜像而 fidelity=导出同款渲染，校验方向反了。三连修：parity 旁路 +
同键 LIVE 不降级已就绪真身（LIVE_SKIPPED_FIDELITY_CURRENT）+ 迟到 seek 回调阶梯自愈；
程序级实证暂停在 cue 内 kind=fidelity 全程稳定、画布可见有像素（最后一环 mpv 合成需用户
真机确认）。**演示带**：三格 storyboard → 单条宽幅条带（16:9 裁底部 62%，24 帧循环，
2.86:1，agy 评审字幕/粒子/筹码清晰）。**样式面板「特效字幕调整」**：字体/字号/颜色
→"将请求 AI：…"修改意见（永不直改 recipe）+补充要求+范围（当前/说话人/全部特效字幕）
+批量 refine+套用全部。**默认 provider= grok_account**（无历史选择时），探测 8→20s。
视觉要求框收敛为两行输入；ai_route 删除（缺省显式 web）。8 单测+46 回归绿、headed 9/9。

第十五轮（AI 字幕六项收敛）：**grok"生成到一半已取消"**=stall 看门狗触发被 provider 的
第十五轮（AI 字幕六项收敛）：**grok"生成到一半已取消"**=stall 看门狗触发被 provider 的
"已取消"文案误分类（字符串匹配失败）→ 显式 `stall_triggered` 标志根治：stall 现在归类超时
并回退内置主题、消息带原因、用户取消也落 trace；CLI stderr（认证错误唯一出口）转事件进
状态行。**deepseek 无输出流**=HTTP 无流式 → `post_chat_completion_stream`（OpenAI 兼容 SSE，
失败自动回退整段）。**压制"卡死"**=没有挂死——用户真实工程 4145 帧在 dist renderer 完整
复跑 462s 成功，两次"卡死"是用户 31-44s 放弃（CLOSE 时序实证）+ 帧渲染期静默无 ETA →
`Rendered N/M+剩余时间` 解析 + 首渲时长预期提示 + 300s 停滞看门狗 + 进度落 jsonl。
**功能三项**：AI 面板应用范围（当前/说话人/全部）；草稿三格 storyboard 升级 17 帧真实动画
循环播放；**特效字幕档案**（`.2byte-theme`：自包含 theme.html 纯浏览器可播动画+JSON，导出/
导入按钮）+ **AI 迭代修改**（自然语言改字体/颜色/文字，失败保留原主题，修改后自动重应用+
重启动画）。12 单测+77 回归绿；headed 真项目 16/16。十四轮见下。

第十四轮（web 主题应用链根治+倍速三源修复）：**视频层字幕消失**=第五轮网格量化插在
`relative_ms` 赋值前，任何 web 主题 cue 进 `_schedule_advanced_preview` 即 UnboundLocalError
（被 Qt slot 静默吞）→ LIVE 不发布+原生被压制=彻底隐形——十三轮 NameError 修复首次放行了
应用链尾部，揭开此坑（用户日志 cue26 owner=none 而 cue24 正常实证）。**应用/保存按钮**：
web 路线 stash `_pending_web_theme`，应用=重套当前 cue、保存=入库进特效字幕库；**草稿演示**：
三帧 storyboard（入场/持住/出场真实 HTML/CSS 仍帧）。**倍速跳变**三源齐修：reveal 落位
72%@阈值 76%（4% 余量跳变风暴）→85%/30%；LIVE GUI 线程同步光栅 455ms→离线程+像素预算→32ms；
≥2x 网格预取降级单帧。headed 真项目 9/9（4x p50 20ms、跳变 35→2）。EOF 拖动已恢复（用户确认 ✓）。

第十三轮（三根因三修）：**AI 草稿卡死**=第四轮起 `_finish_ai_progress_bar` 混入异作用域
trace 块，每次生成完成必 NameError 中断 slot（卡片不更新、主题不应用）——trace 归位修复；
**EOF 黑屏真根因**=片尾播头落在半开区间外被判 gap → 应用主动 `stop` mpv → idle 拒收一切
seek（mpv.log 实证时序），且 EOF 恢复分支的 `["set","pause",True]` 被 mpv 拒收连吞主 seek
——尾部 keep + 同路径重挂 + `set_property` 三层修复，headed 真机 14/14 PASS；**倍速卡顿二段根因**=节流拍频（16ms 源×20ms 门槛×singleShot → 10/32ms 交替，stdev 12ms）——常驻 20ms 刷新定时器，实测 50.0Hz/stdev 0.9ms。

第七轮：**双语视频层**落地（ASS 第二行：0.66 缩放/主文上方/随 bilingual_mode 开关；
web 主题 {{translation}} 全链路+金样例副行）；**AI 生成独立进度窗口**；渲染路线固定网页主题；
agy 默认 --effort medium；翻译批 20（速度×2）。ASS 双语开/关断言+50 项套件绿。

## 阶段编号对照（检索历史前必读）

历史上有**两套主编号轨道 + 两套审查编号**，"P0/P1" 在不同日期含义完全不同——看到编号先看日期定轨道：

| 轨道 | 时间 | 内容 | 产出 |
|---|---|---|---|
| 产品轨道 P0…P22 / P25.x | 08-02 → 08-21 | 早期 UI/安装器 → 全库审计 → 词库自学习/Profile/SpeakerManager（P22 RC 冻结 commit `00eeb1f`）→ Transform 证据体系（P25.2.6） | 旧 HEAD `a520201` |
| 阶段轨道（08-22 编号重启） | 08-22 → 09-01 | GLM53-P0..P4（主题引擎）→ GROK46-P5..P6.1（拾色器/NLE 骨架）→ CODEX-P6.2..P6.8（媒体 ingest/子进程纪律/overlay）→ P7.x（运行时基建/视觉所有权）→ P8A/B/C（打包真实工作流/创意引擎/闭环）→ P9A-R1..R8（Build Truth/真实推理/ASR schema v2/清理）→ **P9B（双渲染收敛，最新有报告轮）** | 已入 Baseline A |
| 阶段轨道尾部（编号回摆） | 08-31 → 09-01 | P23.1 / P24 / P24B / P25.2.7+ / P25.3a–e（视觉原语、overlay 几何、播放真相源/缓存/AI 收敛、Advanced 稳定验收）——只有 scripts/tests 证据，无报告 | 已入 Baseline A |
| 审查编号 | 08-12/13 | PROJECT_AUDIT（P0-1…P3-31）与 DEEPSEEK/GROK 复审（P0-01…P3-01） | 5 项未关闭（KI-5） |
| 基线固化轮 | 09-01 | 本轮：Baseline A（docs/renderer/core/studio/tests/build 六提交）+ 收敛（test 修复 ×10 文件、孤儿审计模块 ×5 删除、卫生门修复） | HEAD `ccf63b5` |

新工作命名：`docs/exec-plans/active/` 里用 `YYYY-MM-主题`，**不要再开新编号轨道**。

## 子系统健康度（2026-09-01 基线固化后）

| 子系统 | 状态 | 依据与遗留 |
|---|---|---|
| Recognition 转写核心 | 🟢 稳定 | ASR schema v2 冻结；build id v7.18 四文件统一；kiro：KI-5 五项待确认 |
| Studio 编辑/时间线 | 🟢 定向验收通过 | EditSequence/Undo；2026-09-08完整图autosave、事务门、会话/代际隔离、恢复双校验与真实杀进程测试通过 |
| Studio 播放 | 🟢 定向验收通过 | mpv唯一时钟；叠加改ffmpeg进程管道，源码/headed/frozen三轨1×/2×及seek/回收通过，性能页可复制数据 |
| 视频图导出 | 🟢 定向验收通过 | Native/Advanced共用全轨栅格与效果，12项真实成片测试；新增无损临时阶段的CPU/磁盘成本 |
| 视觉双渲染 | 🟢 源码层稳定 | LIVE 无条件发布 + bbox 层缓存 + 原语/几何/稳定验收（P9B/P24/P24B/P25.3）；**新增 Web Visual Theme 路线（2026-09-02，见下）** |
| UI/主题 | 🟢 定向验收通过 | 四主题token统一；高频Studio组件单一参数化所有权，四主题headed自视验收；低频legacy兼容层继续保留 |
| AI/Provider | 🟢 CLI 路线已通 | **KI-4 根治（管道死锁修复，agy 22-44s 稳定）**；DeepSeek PASS；登录无头化（URL 应用内可点）；unified_glm 路由契约待确认（KI-11） |
| AI 视觉设计 | 🟢 双路线 | 受信原语图（原）+ **网页主题 HTML/CSS（新，AI 31-44s 直出 Balatro 级主题，GLM 评审 8.5/10）** |
| 打包/安装/更新 | 🟢 本批冻结验证通过 | 85f2718独立包dist/2ByteASR-pipeline，1366.4MB/416文件，8项进程内审计及源码身份通过；未替换占用中的旧目录 |
| 测试 | 🟡 真相已量化 | 1649 测试/181 文件；**164 文件全绿**；剩余 15 文件分类见 KI-11（GDI 7/超时 1/门控 1/几何 3/AI-V4 fixture 3——语义裁决 0 产品 bug） |
| 工程文档 | 🟢 已治理 | 本文件为状态 SoT；架构 docs/architecture/；历史 archive+INDEX |

## 正在进行

**Studio 音频/双轨流畅度修订（2026-09-07，源代码+headed 验收完成，EXE 冻结验收待做）**
[`docs/exec-plans/active/2026-09-studio-audio-motion-followup.md`](../../exec-plans/active/2026-09-studio-audio-motion-followup.md)
——真人反馈批：①首页工作台改暖牛皮纸整卡可点（独立于绿色选中态）②**音频统一**=mpv 永不开声
（--aid=no），全轨单 ffmpeg PCM 混音→单一应用 sink（Windows 混音器不再双条目），缓冲 200→60ms，
seek 漂移 -40~-180ms→±10~85ms 不再渐增 ③FLV 后台无损 remux 索引缓存（IndexedMediaCache，
传输边界采纳），命中后 seek ~400ms ④时间轴 p95 82~93→37ms（播头 16ms Precise+时间轴静态缓存
+seek 代际+overlay 写盘/投递下沉专用线程）⑤seek 期间 V2 恒可见 ~400ms 收敛 ⑥**关停楔死根治**
（三轮消融）：跨线程 frame.toImage() 使 WMF 样本越会话存活→会话析构与 GIL 编组互等；终局=控制面
回 GUI+转换内联+close 清理线程预孵化+事件交接，headed 实测 EXIT_CODE=0 ⑦识别弹窗删快速分析
（恒最终字幕）⑧拖入可选新建 V3/V4 轨道。agy 已按用户指示重新启用（覆盖同日早间停用），四图分析
+双主题审美复核通过。提交 d95c9e5（UI）+8636ab8（播放/音频/关停）。**EXE 已重建入位 dist（7bc24e8，2026-09-07）**：
frozen 打开双轨工程验证通过（mpv 走索引缓存时钟正常、V2 合成绘制、字幕 LIVE 管线、
identity=git 7bc24e8）；关闭链完整+硬终止已尽，唯 frozen 退出残留 0% CPU 僵尸进程=KI-20
（NVIDIA 驱动×Qt ffmpeg 媒体后端内核卡死，TerminateProcess 亦无法收割；不挡二次启动，
实测在场二次启动正常）。剩余：map+memcpy 安全转换管线（拿回跨线程转换 ~8ms）、KI-20 待
Qt 升级或叠加层解码进程化。


**UI Polish Recovery（2026-09-06，Session 0 取证准备完成，Qt 验证与 checkpoint 提交受阻）**
[`docs/exec-plans/active/2026-09-ui-polish-recovery-master.md`](../../exec-plans/active/2026-09-ui-polish-recovery-master.md)
——用户定调"保留大布局，修字体/轨道显示/CTA 层级/小元素"。核心诊断（代码级实证）：①首页 CTA
塌权重=app 级三条 `QPushButton#primary` 级联、`control_qss`(13px/500) 最后拼接必胜（MainWindow
从无窗口级样式表，8beb621"窗口级优先"论据被证伪）；②字重体系无治理（TYPE_SCALE 无字重维度、
typography.py 弃 Heavy 与用户"思源黑体 Heavy 主视觉"诉求冲突、CN/SC 族名混用）；③V2 播放
不显示=五十轮 EXE 修复真屏待裁定，trace 三分支可定位；④工作区 15 未提交文件已逐文件分流
（✅保留/⚠️验证/🔶回议）。执行顺序/验收标准/禁忌项见 master §10-12 与
`docs/design/2026-09-ui-polish-guidelines.md`；进度续记 recovery-worklog（append-only）。
本轮补充：15 文件 AST/JSON 静态检查通过；原样副本/SHA256/完整与✅选择性补丁在
`tmp/ui-polish-recovery/session0-entry/`。五界面/QFontInfo 探针已编写且 AST 通过，尚未运行。
`.git/index.lock` 写入被沙箱拒绝，未生成 commit。字体产品修改等 before 基线通过后再开始。
当前代码已把 `on_accent` 接到 `text_on_accent`，前轮“固定白”结论已纠正；工程卡局部硬编码仍待验证。

**Studio NLE 产品化交接（2026-09-05，审计完成待 Astra 实施）**
[`docs/exec-plans/active/2026-09-studio-nle-productization.md`](../../exec-plans/active/2026-09-studio-nle-productization.md)
——GLM 产品架构审计轮（代码走读+真实工程 headed 截图，无产品代码改动）：核心结论=用户持久化
布局已收起全部侧面板（时间线是真正重心）+**叠加轨/transform/混合/绿幕导出链全丢**（video_tracks
无 render 消费方，ADR-0005 决策 3 未实施）+时间线缺 scrub/吸附开关/JKL/TC 输入/InOut UI+
视觉三体系并存（QSS 字面量 retheme/design tokens 无人用/视频 tab QGroupBox）+播放每 20ms
全高重绘链。给 Astra 的第一轮建议=Timeline-First Professional Pass（交互+视觉+性能 vertical
slice，零 schema 改动），P0-5 导出效果链独立成轮。

2026-09-05 continuation 已完成首个交互切片：标尺 scrub（Shift+左键/中键保留平移）、时间轴吸附按钮与
S 快捷键（`studio_state.timeline_snap_enabled` 持久化）、mm:ss.ms/hh:mm:ss.ms 时间码输入及小时位显示、
ruler 主刻度对比背景。已做 Python 编译与 helper 断言；本机当前缺 PySide6/pytest，headed 与完整单测待在
可运行开发环境复验，不能标记 USER VERIFIED。

四十三轮（2026-09-05）：**完成（EXE 已换入 dist，60338e4）**
[`docs/exec-plans/active/2026-09-05-round43-studio-recognition-feedback-batch.md`](../../exec-plans/active/2026-09-05-round43-studio-recognition-feedback-batch.md)
——待用户真机验证（词库 chips/零态卡/取消反馈/进度往返/API 全名/变换框/换工程残留；
阴影移动后消失=KI-17 需用户提供工程样式细节）。

四十二轮（2026-09-05）：**完成（EXE 已被四十三轮替换待重建）**
[`docs/exec-plans/active/2026-09-05-round42-studio-recognition-background.md`](../../exec-plans/active/2026-09-05-round42-studio-recognition-background.md)
——待用户真机验证（Studio 弹窗 API 方案/二级选择/词库勾选摘要/后台芯片+取消/失败原因可见/
MAI 测试连接变绿）。

三十三轮（2026-09-04）：**完成（EXE 已入位 dist）**
[`docs/exec-plans/active/2026-09-04-round33-api-usage-chain.md`](../../exec-plans/active/2026-09-04-round33-api-usage-chain.md)
——待用户真机验证（点使用不再重复弹窗/401 根治/API转写方案/当前 API 显示）。

三十二轮（2026-09-04）：**完成（EXE 已入位 dist）**
[`docs/exec-plans/active/2026-09-04-round32-model-workshop-api.md`](../../exec-plans/active/2026-09-04-round32-model-workshop-api.md)
——待用户真机验证（API tab 六卡/新模型配置与转写）。

三十一轮（2026-09-04）：**七项反馈源码+测试+headed+agy 9.2 全部完成**
[`docs/exec-plans/active/2026-09-04-round31-user-feedback-batch.md`](../../exec-plans/active/2026-09-04-round31-user-feedback-batch.md)
——**EXE 待重建**（sensevoice_worker.py 新文件需随包；重建后用户真机验证：
SenseVoice 快速分析/Qwen3 增量粒度/剪辑面板/词库下拉/最小化后字幕不消失）。

**（二十九/三十轮已闭环等实测：见下。）**

剪辑对位与播放流畅性轮（2026-09-04，三十轮）：**完成**（七修+headed 24/24+EXE 已入位 dist）；
[`docs/exec-plans/active/2026-09-04-timeline-cut-playback-alignment.md`](../../exec-plans/active/2026-09-04-timeline-cut-playback-alignment.md)
——待用户真机验证（真实长视频剪头/剪中/撤销/重开工程）。

剪辑助手召回质量轮（2026-09-04，二十九轮）：**完成**（源码+测试+headed+agy 9.1/10；
EXE 已随三十轮重建入位）；
[`docs/exec-plans/active/2026-09-04-clip-assistant-recall-quality.md`](../../exec-plans/active/2026-09-04-clip-assistant-recall-quality.md)
——待用户真机验证（真实弹幕 XML+字幕工程跑一次分析）。

CLI 登录态管线全覆盖轮（2026-09-04）：源码+测试+文档已完成（HEAD 516d11d）；
[`docs/exec-plans/active/2026-09-04-cli-login-pipeline-coverage.md`](../../exec-plans/active/2026-09-04-cli-login-pipeline-coverage.md)
——待用户真机验证（Grok/Gemini 登录完整跑识别+断句；DeepSeek 预设模型列表），
EXE 与并行 27 轮一起重建。

Studio 剃刀/合并响应性轮（2026-09-03）**已完成**（plan 已移入 completed/
`2026-09-03-studio-razor-merge-responsiveness.md`）：性能+交互+测试+headed 验证全绿；
EXE 待重建换入（见下一步）。
Active plan：[`docs/exec-plans/active/2026-09-03-recall-quality-grouping-reliability.md`](../../exec-plans/active/2026-09-03-recall-quality-grouping-reliability.md)
——识别召回质量轮：T1~T6 完成（重复段剥除/断句熔断/阶梯串/识别记录主题/缓存版本/
守护测试），T7 收尾中（EXE 已构建至 dist-staging 待换入，**已被本轮源码更新超越，
需与剃刀/合并轮一起重建**）。
[`2026-09-agent-cli-embedded-and-web-themes.md`](../../exec-plans/active/2026-09-agent-cli-embedded-and-web-themes.md)
——任务 A/B 完成后已连续跑二十三轮用户实测反馈闭环，残余项见 plan 各轮记录。
0.2.0 Release Readiness plan 并存暂挂（其 T2 已被 KI-4 根治覆盖）。

## 下一步（按 active plan 顺序）

1. **用户实测（EXE 已入位，现在就能测）**：
   - 三十轮（剪辑）：真实长视频（≥30min）开工程→解锁视频轨→Q 剪头/剃刀删中段/W 剪尾
     ——①剪掉开头后播放的应是**保留段内容**（时间戳=删除点之后）；②播放/拖动/暂停全程
     无卡死循环、播头匀速；③跨切点自动跳到下一段；④到时间轴末尾干净停住、按播放从头
     重播；⑤撤销（Ctrl+Z）恢复完整时间轴；⑥保存重开工程位置正确。
   - 二十九轮（剪辑助手）：真实弹幕 XML+字幕工程跑"分析录播"——连续高能聚长候选/
     安静精彩段召回/3600s/自动收起/证据行/模型下拉。
   - CLI 登录轮（已随旧 EXE 验证过）：Grok/Gemini 登录完整跑识别+断句二轮。
2. 识别召回轮遗留实测：s4前瞻.wav 重跑断句走云端验证；主题切换验证识别记录页跟随。
3. 速度下一档（风险大）：FireRed/Qwen 两 GPU 阶段并行化（显存阈值策略）。
4. Web theme 残余 + 0.2.0 plan（T1 余下 KI-5 定性 → T3 AI-V4 fixture → T4-T6 发布物回归；
   KI-11 新补 4 项存量断言失败可搭 T3 一并清；KI-15 两项 p63 存量断言同批修）。

## 状态变更日志（倒序，一行一轮）

- 2026-10-07：统一R3同源候选固定构建/配对材料交付，九组真实识别封存219PASS/0FAIL/8声学未执行，源码隔离期间冻结Studio181/工坊43/完成页11通过，原木刻非Remotion透明路线及128帧合成实测；六旧树144668文件/21封存不变，公开许可阻塞、7B资源/推理未验证、Mac/真人质量及完整AI迁移继续单列。

- 2026-10-06：存储／模型永久删除／完成页与词库输入独立完整包签收；设置12、FLV173、完成73×2、词库32/11、代表短导出243，原件10和17360整包逐SHA保持；常规自有回收181784324逻辑B，真实目录只读，既有失败及历史80待核分列。

- 2026-10-06：完整r4独立候选交付状态更新；18整窗、普通词库保存启用重启、真实工程离线delivery117及v13零ASR文字复核阶段通过；一次云端超时、后续导出驱动失败与待审保留，日常dist/真实个人库未改；运行前后BuildTruth零差异、17340整树逐SHA保持、10个指定原文件保持，最终r4第三人工样本49项通过，计划按分阶段范围归档。

- 2026-10-03：新建空工程Fraction(0, 0)修复并更新日常EXE；49离屏回归、源码/冻结/根入口各36实际GUI门通过，Build Truth与完整载荷提升SHA一致，上一包完整保留。

- 2026-10-02：工程36修复包成为根/开始菜单日常入口；完整载荷与清理后GUI复验通过，dist/tmp旧目录清理、必要材料校验归档及回退保全完成。

- 2026-10-02：工程36 E源/工程时间映射与179静态字幕WinError206修复；46回归、源码及冻结各20真实GUI门/整片解码通过，本地Setup14ddfaee…67cae交付。

- 2026-09-30：英日README、演示和指南共6文档更新GitHub main（cb44e9c1），多视口/108链接/远端字节及渲染通过。

- 2026-09-30：中文产品首页精简并快进更新GitHub main（d5db5a42）；19文件远端对象、3文档/5GIF回读与GitHub渲染HTML通过，主页PNG+五固定镜头GIF生效。

- 2026-09-29：以播放头目标/手选/编辑会话分工替换旧E规则，恢复取消选择，导出前后缀独立MRU与空值，删除整个检查页；源码/候选/实际日常EXE及重启、交叉回归通过，旧失败与未验边界见completed/2026-09-29-cue-target-affix-checks.md。

- 2026-09-28：通用片段与实时关联波形、持久说话人展示名接入日常EXE；232项定向回归和日常真实事件通过，同PCM Nemotron官方/集成/MOSS阶段对照完成，真人身份质量仍开放，见活动计划`2026-09-28-universal-tracks-speaker-quality.md`。

- 2026-09-28：配置/音频/字幕保真日常EXE交付；208项自动回归，源/EXE各24+15+15配置播放、37时间轴、46真实说话人任务；真实DeepSeek HTTP200，最终EXE目标进程WASAPI有信号；源码系统静音、物理听感及原声20位置未验，详见完成计划。

- 2026-09-28（Studio多素材与口播）：锁轨/QW/跨轨/全工程播放及本地VAD候选交付独立包，213定向、源码101+62、最终EXE99及18项成片检查通过；Windows进度读锁恢复、代码同一性与剩余边界见completed计划。

- 2026-09-28：归档Windows模型QA并清理已验证冗余，最终安装/模型可用性复验通过；保留唯一证据和Windows占用字体，未通过项转KNOWN_ISSUES。

- 2026-09-27：Windows安装版模型/小屏独立r9交付；12/13本地完整最小闭环PASS、Omni权重PASS/推理BLOCKED；16资源冷下载，干净VM SenseVoice闭环PASS，显示6/9组合及原VM300%原生操作PASS，3组合NOT VERIFIED，保留活动计划中的平台与显示开放项。

- 2026-09-26：真实RIG证据恢复与候选工作台闭环、Noita v9三组源像素动作交付源码候选；103项定向测试、RIG59/Noita43项实际UI、14段全解码通过；用户授权后1次真实Grok尝试因TLS/模型清单错误失败、无正文/无重试，计划继续active。

- 2026-09-26：Noita v8原创四方向、AI指导/组件路由、三级展示副本与30fps透明代理接入；71项真实UI、180帧1080p生产导出全解码及缓存源像素验证通过；源码候选交付，性能/首次缓存/模型与实机素材边界见首条。

- 2026-09-25：交付冰川/纯字幕预览r3，关闭普通占位并修复后续普通句交接；192回归/27渲染/源码与冻结各57UI通过，最终包850输入Build Truth零差异；Codex原创与0外部模型调用如实标识。

- 2026-09-24：交付r5后续独立修复候选1c879497；CLI真实截断/事件、网络信任诊断及音频边界有生产修复，6次新请求和全长PCM分层验收；新稿、来源403、历史TLS根因及真人听感保留开放。

- 2026-09-22：按用户授权将封面字体修正0.2.4/2ba8ea4接入日常；123字体家族、内置中文名称优先、中英文查找与空输入保护；48项定向回归、冻结/根入口offscreen与包资源核对通过，完整保留888d610旧包。
- 2026-09-22：0.2.3/3fec45e 本地封面独立候选完成；三入口、全图片手柄等比、自包含模板副本与完整图层位置恢复；38项检查及静态包核对通过，实际屏幕交互待用户，日常入口未改。
- 2026-09-22：可选 GIMP 封面接入交付独立 0.2.2/d904a71；显式选择、无安装回退、专用精简/完整工作区与应用主题接通，52项定向检查及静态包资源核对通过。日常入口未改，实际图形流程待用户，旧CLIP_MAPPING及系统遗留不重跑/不更改。

- 2026-09-21：AI文字主导策略/整稿美术修订及恢复边界交付ceb71a4；CRT/熊/新木刻作品与日常新生成到实际9秒导出留证，美术稳定性、熊严格像素与重开审计缺口仍开放。

- 2026-09-20II（四修轮）：换绑风暴门根治首媒体黑屏（用户日志三连 replace 实录）；dropEvent 落点换算+playhead 跨工程残留→首媒体强制 0+原子 load-at-0；识别方案 last_selected 四点固化+返回主页恢复全局；HEX=焦点看门狗抢模态对话框→editingFinished 吞中间态，修=模态期不抢+任意窗口编辑中+编辑/提交分离。15 项新回归+headed MP4/FLV 各 10/10+真窗口方案/HEX 全链+EXE a59d5e6 frozen 冒烟。见 completed plan 2026-09-20-first-media-black-playhead-plan-hex。

- 2026-09-20（三修轮）：完成页运行日志横向恒最左（append 光标停行首+钉 h=0，全路径统一 helper）；MOSS 中文乱码根因=`python -I` 隐含 -E 无视 PYTHONIOENCODING/PYTHONUTF8，ACP=936 子进程 GBK→UTF-8 解码 U+FFFD，修=`-X utf8` 穿透隔离模式覆盖 7 个 spawn 点；DeepSeek vision-exp 复活=方案快照 llm_config_ref 回灌+运行前自动保存固化三环链，修=RETIRED_MODEL_IDS 墓碑三层拦截+保存时同步方案书签+AI_CONFIG_SAVED/AI_REQUEST 留痕。21 项新回归+真实 venv 链路+真实 profiles 副本+真实 API+headed+frozen `--runtime-fixes-audit` 全过；EXE=7a6cd1a 已入位 dist。见 completed plan 2026-09-20-log-scroll-moss-utf8-deepseek-persist。

- 2026-09-20：交付a64db1e字幕故障隔离/快速原生与ECAPA分轨/短身份恢复/阴影与压制布局；最终EXE及日常入口通过，完整导出173.107s且MP4与基线逐字节一致；11.3%耗时差异和人工身份/唇音门如实保留。

- 2026-09-20（四项返修轮）：填充色不达画面=FillEditor 路径颜色只进派生样式而解析层从 base_preset 读外观（派生仅贡献几何）→appearance_override 同步写入+成片全黄验证；句内空格=排版函数从未接入工程建立链→intra_phrase_spacing（幂等+词级停顿门+组合词保护+11 测试）接入 finalize_cues+当前工程 30 条应用；术语"地刺"=confirmed 学习映射（蝶式/叠式→地刺）裸替换（三路 ASR 0 次听到"地刺"）→映射修正（备份）+FireRed 重听 17 片段定谳+当前工程 17 条逐条修正（16 叠势+1 第四）+修正 SRT 交付桌面；重叠分层=成片画面验证（两行 y=883/1035 无遮挡先说者在下）。EXE=fbbc2d8 Dirty=False 入位+冒烟 exit0。见 active plan 2026-09-20-rework。

- 2026-09-19 III（真机八项反馈批）：剃刀键盘失效根因=原生子窗口 churn 把 Win32 焦点打 NULL（真机实证 GetFocus=0/Space 零分发）→三层焦点自愈（ready/结构编辑+2s 前台看门狗）；工程库 5s=全库富化 4.3s→持久化索引（首屏播种 3ms/热扫 104ms/删除清索引+扫描代次）；播放头侵入轨头=竖线无 clip（像素验证零入侵）+解除最大化 move 钳制；Ctrl+K 复用剃刀命令链；样式五修（默认全部字幕/预设立即刷新/范围扩散用当前样式/几何勾选门控+transform 清理）；抢话自动分层 subtitle_stacking 三链注入（先开始者在下/纯显示偏移零写回）。跨切点播放采样连续（74 样本零跳变）。回归全绿（存量失败核对非本轮）。见 active plan 2026-09-19-razor-keyboard-timeline-library-style-stack。

- 2026-09-19（EXE FireRedVAD 子进程路由）：frozen 下 FireRedVAD 必然回退轻量检测的真因=VAD 在 GUI 主进程 import torch 链而 frozen 无 torch 栈（报 soundfile 只是 import 顺序表象，.venv-main 本就装着 soundfile/kaldiio/knf）；修=detect_firered_vad 重写为 main runtime venv 子进程（新 firered_vad_worker.py，与 AED worker 同架构）+lock environments.main 补四包+spec/dist 补拷 worker；端到端真模型真音频 34 区间/311ms，preflight+workshop 33 过、pipeline 35 过。见 completed plan 2026-09-19-firered-vad-subprocess。

- 2026-09-19（EXE API识别修复）：frozen 下 API 主力转写必败=facade 模块 `subtitle_core.py` 从未进 dist（2643b5d 2026-09-16 把 API 转写搬进外部 venv 子进程 `asr_api_worker.py` 后才产生该依赖；FireRed worker 不导入它所以一直没暴露）；修=spec 根级清单补 `subtitle_core.py`+当前 dist 手工补拷立即恢复（venv python 实跑 workers/ 副本走完全部导入链验证，KeyError 'audio_array'=到达业务层）；下次正式重建 EXE 起 spec 自动生效。

- 2026-09-16：39f5249 用户故障独立包完成；48 文件390项相关回归、包内六项正常入口、Build Truth零差异；短cue/严格性能及HTML冷启动镜像差异明确保留。见本轮 completed plan。

- 2026-09-09（四P0限时收口）：私有隐藏Node/显式登录、音频端点及混音EOF恢复、阴影draft、AI分阶段checkpoint；69项定向+源码225秒19门+冻结60秒11门通过，唯一EXE为83fe30f；原弹窗未定性、唯一真实模型275秒无正文继续保留，停止扩展。

- 2026-09-08（第69轮）：339215a→ad3dc5c的13个提交修复官方登录/就绪/V2/独立音频/G/Web，r3独立EXE与源码/冻结矩阵、真实4×300s及1×1200s、WASAPI240窗对照完成；KI-24/26关闭，Web254ms长尾、长播−186ms观察偏差、淡入/冻结前台图/人工gate转活计划，旧数据和包保留。

- 2026-09-08：cfb5eb7+f9c8ac3补齐Studio主题/工程库交互、实时字幕变换及多轨撤销；123项定向+冻结34/22通过，独立studio-polish包；全窗闪黑保留KI-23、旧音频导出兼容分支记KI-24。

- 2026-09-08（播放/导出/恢复/设计）：叠加ffmpeg进程管道，完整视频图进入Native/Advanced，Ctrl+Shift+P性能页，autosave完整图/事务/会话/代际/恢复校验，高频组件参数化；132项定向测试+四主题自视+冻结8/8，85f2718独立EXE交付；用户停止agy通路，整仓发布卫生门3项存量失败保留。
- 2026-09-07（五十二轮）：clip尾部残留三路径收口（tail/degenerate resync+audio-only suspend）+返回主页楔死（转换极性bug确定性drain）+多轨倍速合帧限速+UI批（时间码/剪辑tab/暖夜炭暗色/typography/工程库）；headed矩阵+生命周期5轮+agy五轮全过；694b381+801b577+8f242df，KI-21/22新记，EXE重建中。
- 2026-09-07（EXE重建）：六轮构建定位frozen退出楔死=Qt ffmpeg媒体后端×NVIDIA驱动内核卡死（停放+硬终止缓解，KI-20不挡启动）；dist=7bc24e8，旧包备份dist-prev-3f5f10a；打开/播放/关闭链frozen验证过。
- 2026-09-07（Studio音频/双轨/关停）：单一音频会话+FLV索引预载+时间轴p95 37ms+seek V2不消失+关停楔死根治（跨线程toImage禁用）；暖纸整卡/控件对比对齐/删快速分析/新建轨道；agy重启用；d95c9e5+8636ab8。
- 2026-09-07（Studio视觉与性能）：首页重心/工作台、同行XY圆角视频面板、V2蓝色轨道去六点抓手；缓存重复路径解析/波形并后台扫描Hub，导出等比只读。72项回归、暖/暗headed与冻结验证；9a7d18a包已替换dist，冷首帧229ms、常态约60fps，旧包完整备份。

- 2026-09-07（首页层级与V2同步）：Medium正文/Heavy重点、首页CTA与Studio入口、缓存选择器会话置顶、高级设置整合和视频面板；92项回归、真实窗口与冻结包核验，89961e3包入位dist；V2常态约60fps，首次播放一次48fps波动保留跟踪。

- 2026-09-06(UI Recovery Session 0 准备)：用户授权接力；保存 15 原有修改与✅选择性补丁，静态解析通过；新五界面/字体探针待运行；纠正 on_accent 旧判断并读取随包 OTF 家族元数据。Qt DLL/审批代理 403/沙箱 Git 写权限阻塞，未提交、未截图、未开始 Chunk A；USER VERIFIED: NOT VERIFIED。

- 2026-09-06(四十八轮·EXE) EXE 重建入位 dist：f30a772（staging 增量 81s×3——含 argv 修复两次重打）→argv 开真工程 120s 冒烟（24 采样存活，PrintWindow 证工程链执行"素材离线"标题）→swap→18s 复验全过；dev headed verify 受阻于 KI-18 以单测+像素断言+EXE 真机替代
- 2026-09-06(四十八轮) 实测反馈四项：A2 图标擦除=快速路径 1 漏音频行（泳道堆叠 A2 夹在视频联合矩形内）补画；拖拽换轨=层级对调语义（agy 判定，双泳道高亮+⇄指示条+抓手/光标/角色文字，撤销序列插入）；V2 不显示=compositor `track==base_id` 启发式在缺主轨层时误判 mpv 已服务（播放头在 V1 空隙必触发）→只认 primary_media/路径相等+HEVC 端到端复现验证；主页回滚 03bd900 紧凑化；argv .2byteproj 直开修复（此前工程冒烟未真开工程）。KI-18=dev 布局敏感 Qt AV（同语义布局翻转实证，无逻辑 bug；EXE 布局独立裁定通过）。单测 67 绿+1 skip
- 2026-09-06(四十七轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=57c66f7 Dirty=False、398 源文件、1380MB/15694 文件、增量 189s）→argv 开工程 120s 冷启动冒烟（24 采样存活+标题正确+干净退出）→swap 换入→18s 复验全过
- 2026-09-06(四十七轮) 用户四图反馈批八项：主页删双语/剪辑助手（编辑态才显示）；V2 轨头图标划过即消失=paintEvent 快速路径清背景不补画（_paint_video_lanes/_paint_video_lane_headers 双修，阴性对照证明探针有效）；Audio master 可取消→mix_all 全轨混音（mpv 出 base+引擎池出叠加层，多 solo 全响）；V1↔V2 双向拖拽（V2→V1 序列覆写插入 overwrite_insert_segment/V1→V2 提取，CompositeMediaCommand 单步撤销）；审核模式眼镜图标+工具行 themed role 统一；删面板头「字幕显示」文A按钮；V2 不显示根治=按编码判代理（HEVC MOV 直通 WMF 恒无帧）+同源强制代理（source==mpv 被跳过）；A1 空轨压暗不再盖轨头。单测 16 新增+回归 200+ 绿；headed 22/22；agy 8.2/10 四目标全确认

- 2026-09-05(四十六轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=64bce08 Dirty=False、394 源文件）→120s 冷启动冒烟→swap 换入
- 2026-09-05(四十六轮) 叠加显示根治+轨道换序+面板重排：真机工程复现（FLV 主轨+1080p60 MP4 叠加，polys=0 不画）=播放中帧滞后 316ms>42ms 硬容差（四十五轮 360p 小帧假阴性）→帧龄判据（age≤600+delta≤1500）+暂停 seek 播放至目标帧自动暂停（替代 0ms play/pause 对，大文件 1-4s 落位）；轨道头名称区拖拽=整轨对调（z+泳道同步可撤销）；面板 Premiere 化（运动/混合/绿幕三组，双值同行）；headed 5/5+回归 21 绿+内置评审 8/10（agy 过期待重登）；EXE 待重建

- 2026-09-05(四十五轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=daec1c4 Dirty=False、393 源文件、1380MB/15693 文件）→120s 冷启动冒烟→swap→18s 复验（存活+标题正确）全过
- 2026-09-05(四十五轮) 片段自由拖拽+ADR-0005：泳道反转（Premiere 语义 z 序高者在上，V1 最底）+纵向拖拽触发（moved 只看水平=跨轨拖拽被当点击）+主轨拒绝 reassign；WMF 暂停态 setPosition 不推帧=叠加层 pts 恒 0 判不可见（导入视频不显示收尾）→play/pause 冲刷；VideoClip.effects 契约（blend 6 值+chromaKey 钳制）+numpy 色键+CompositionMode 混合+LRU；视频 tab scrub 行+混合+抠像组；单测 6+21 绿+headed 5/5（色键 75969→945）+agy 9.4/10；EXE 待重建

- 2026-09-05(四十四轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=aafe3bf Dirty=False、392 源文件、1380MB/15692 文件）→120s 冷启动冒烟→swap→18s 复验全过
- 2026-09-05(四十四轮) 429 根治+轨道代理+自动剪气口+ADR-0005：ASR API 全请求过进程级自适应节流（429→间隔指数抬到 6s 封顶+冷却，成功回落）+6 次指数退避（Retry-After）+失败块补扫轮（≤4 轮串行重放，不再丢弃）；导入视频不显示=QMediaPlayer(WMF) 不支持 FLV→非主轨层优先 mp4 代理（代理管线首次接消费端）；轨道层级 reorder/z 序/绘制顺序 headed 实测翻转正常；studio_autocut 能量 VAD 剪气口（阈值+缓冲+预览+可撤销波纹删除）；素材效果子系统（scrub/色键/混合模式）落 ADR-0005；测试 6+headed 6/6；EXE 待重建

- 2026-09-05(四十三轮·EXE) EXE 换入 dist：用户退出实例后 swap（identity=60338e4 Dirty=False、390 源文件、1380MB/15690 文件）→18s 冷启动复验（存活+标题正确）全过
- 2026-09-05(四十三轮) Studio 识别反馈批八项：词库 chips 化（下拉在用户环境点开即关+6项4空白→常驻勾选+空项过滤）；零态"暂无字幕"卡显示识别状态+取消+查看详细进度（跳主页进度页+返回 Studio）；取消反馈落芯片/零态卡（此前只写主页控件=零反馈）；17:40"窗口自己关了"=正常关闭流程（取消无反馈后用户确认 X，非崩溃）+MAI 调用正确实证（150s/294段）；API 项显示完整 服务商·模型 id；变换框 overflow 帽 0.22（visualGraph 装置外扩曾撑到3×）；阴影移动后消失数据层排除入 KI-17；换工程残留=迟到帧复活→publish 媒体门+高级画布清理；测试 21+headed 12/12；EXE 构建至 dist-staging 待换入（用户实例运行中）

- 2026-09-05(四十二轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=a485a93 Dirty=False、389 源文件、1380MB/15689 文件）→120s 冷启动冒烟（存活；WM_CLOSE 不退=与旧 dist 一致的存量行为）→swap→18s 复验（存活+标题正确+identity 复核）全过
- 2026-09-05(四十二轮) Studio 识别五项：MAI 测试连接 404=models_url 拿完整端点拼 /v1/models→端点后缀剥离；词库摘要不刷新=flags 吞 ItemIsSelectable（activated 永不发射，探针实证）；方案下拉 plan_options 同源+二级 ModelPickerPanel（retain+on_closed 恢复）；识别转后台（关弹窗+字幕列表芯片+取消信号+失败任务通知+保留编辑分支=autosave 代次对比+final delta 基线替换）；API 卡死=预检 QMessageBox 被弹窗盖住+singleShot 拿不到失败→同步 _start_run+_run_block_reason 落芯片；15:00 ParseError 实为旧 EXE；测试 15 新增+回归绿（存量 stash 复现）+headed 8/8；EXE 待重建

- 2026-09-05(四十一轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=4cf24ee Dirty=False、1345.9MB/15686 文件）→120s 冒烟（存活+标题正确+干净退出）→swap→18s 复验+frozen identity 复核全过

- 2026-09-05(四十一轮) filetrans ParseError 修复+API 地址可自存：根因=enable_words 非本路线参数（词级自动返回）+context 应为数组格式+工作台域名 parameters 必传，惰性校验致提交 200 执行期才炸→参数只留 diarization_enabled+任务级降级重试（InvalidParameter* 才重提，硬失败不烧钱）；预设 URL 换用户工作台域名+存量迁移；_apply_asr_preset_fields 统一四处不再强制刷新已保存地址；守护 16+回归 77 绿

- 2026-09-05(四十轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=019472e Dirty=False、1345.9MB/15686 文件、oss2/crcmod 已随包：PYZ 24 模块+_crcfunext C 扩展）→120s 冒烟（存活+标题正确+干净退出）→swap→18s 复验+frozen identity 复核全过
- 2026-09-05(四十轮) OSS 临时中转+Qwen Filetrans+弹窗两项 UI 修复：转写风格下拉进 API 服务配置弹窗（用户在工坊"配置"里找不到）；FramelessPopupCombo selectedFirst 选中项置顶（API 服务/主力模型）；temp_audio_storage（AuthV4/uuid key/预签名/真实连通测试/>48h 清理）+preset qwen_filetrans 整段上传→提交→轮询→ms→s 复用行展开（speaker 继承）→try/finally 删对象（取消尽力 cancel 云端）；OSS 凭据 DPAPI+非密钥字段预填；日志 ?[REDACTED] 红线；缓存签名 v3+protocol；守护 13+回归 91 绿+agy 复审全过
- 2026-09-05(三十九轮·EXE) EXE 重建入位 dist（含三十八轮积压）：用户端退出后重建 staging（identity=2ba5ba9 Dirty=False、1343MB/15638 文件）→120s 冒烟（存活+标题正确+干净退出）→swap→18s 复验+frozen identity 复核全过
- 2026-09-05(三十九轮) 转写风格选项+Qwen-Audio 通道检查：api_transcribe_style（clean 默认|verbatim）设置/persist/endpoint 全链；OpenRouter MAI 映射官方 modelOptions.transcribeStyle（官方默认 verbatim→clean 显式传）；verbatim 本地门控孤立语气词保留；400 降级链四步（撤粒度→verbose→provider）；Qwen-Audio 同步协议无时间戳/speaker（官方 API 参考）→删文档外 enable_lid，字级只在 filetrans（公网 file_url 不适用）；守护 9+回归 111 绿
- 2026-09-05(三十八轮) 主页配置修复+旧通道删除+diarization 说话人轨：主页弹窗"配置"无反应=ModelPickerPanel 漏接 api_configure_requested（ModelCard 加信号必须枚举两个宿主）；旧 openrouter multipart preset/卡删除+存量迁移 openrouter_word；speaker metadata 全链保留（S 命名 file-local+word 继承段 speaker+行/段零间隙强制切分+resolver 缝隙）；说话人面板+隐藏（导出/压制 ASS/高保真三 chokepoint）+试听/设主播/仅保留；守护 11+回归 120 绿；LIVE 带未过滤=KI-16
- 2026-09-05(三十七轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=3a167f5 Dirty=False、1343MB/15637 文件）→120s 冒烟（存活+标题正确+干净退出）→swap→18s 复验+frozen identity 复核（git 3a167f5）全过
- 2026-09-05(三十七轮) OpenRouter 字级时间戳通道（opt-in）：官方 JSON input_audio+verbose_json+segment/word 粒度+Azure diarization 请求 MAI-Transcribe-2，words[{word,start,end}] 直通 tokens→真 WordUnit→断句按真字时切；400 降级链（撤粒度→撤 verbose）；白名单四处+工坊卡 mai_transcribe_2_word+场景/指数；不换默认（用户要求主动选择）；守护 8+回归 155 绿；EXE 重建见上一条
- 2026-09-05(三十六轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=b36b7a9 Dirty=False、1343MB/15637 文件）→120s 冒烟（存活+标题正确+干净退出）→swap→18s 复验+frozen identity 复核（git b36b7a9）全过
- 2026-09-05(三十六轮) API 主力真 VAD 切块+完成后入口落工作台：MAI"依旧大延迟"=增量层整块 45s 当语音区间→25s 切缝落连续语流+大停顿级 segment→21 句共享 0→25.2 时间戳→匀速重摊（句首 +8s/数字串烧/切缝"150"重复，manifest 实证）→API 退出增量（全量先 FireRedVAD）+10s 短块+切缝不互 pad+gap>1s 不合并；「压制字幕视频」完成按钮 mode=edit 落 Studio 编辑区；守护 8+回归 99 绿（renderer_restore=HEAD 闪断）；EXE 重建见上一条
- 2026-09-05(三十五轮·EXE) EXE 重建入位 dist：staging PyInstaller（identity=119e8a5 Dirty=False、1343MB/15637 文件）→120s 冒烟（存活+标题正确+干净退出；首跑 exit-0=用户端实例在跑触发单实例让位，复跑过）→swap→18s 复验+frozen identity 复核（git 119e8a5）全过
- 2026-09-05(三十五轮) API 转写真时间戳+文案去 Qwen 化：MAI-Transcribe-2 "3s 延迟"=调用侧 `response_format=json` 丢模型时间戳→块边界 cue+`_distributed_words` 匀速平铺（真实语速 vs 匀速在块中段累积秒级）→`verbose_json`（400 同轮降级 json）段级展开多行+words tokens 直通 WordUnit；"还是显示 qwenapi"=五处硬编码 Qwen 文案（短块警告/整轮失败/复核阶段标签/复核完成日志/校验"请填写 DashScope API Key"）全改 `asr_api_display`/按 provider；"复核没选模型却在跑"=默认 `qwen_asr_backend="api"`（文案点名服务商，默认不动）；空文本=合法无人声块；主力 override 失败透传；429 限流提示；增量/primary 缓存签名 bump `api_timing=verbose_json_v1`；守护 9+API 链 51 绿+分文件回归（存量 4 例=HEAD 已有 stash 复现）；EXE 重建见上一条
- 2026-09-05(三十四轮·EXE) EXE 重建入位 dist：staging 增量 70s（identity=ad6d569 Dirty=False、386 源文件、1343.0MB/15637 文件）→120s 冒烟（存活+缓存 752.6MB 稳定+干净退出）→frozen identity 复核→swap→18s 复验全过
- 2026-09-05(三十四轮) API 链收尾四项：工坊"使用/取消使用"无反应=role="api" 点击链 KeyError 被 Qt 吞（_selection_target 三角色字典）→api 视角映射 primary（三处）；配置后无法改 key→API 卡「配置」+详情「配置密钥与接口」按钮→总是弹窗的 _open_api_key_dialog_for_preset；转写日志按 asr_api_display（服务商·模型）不再硬编码 Qwen ASR API；"最终字幕超过硬性长度/时长上限"整轮失败（2字/5.05s）=短字幕继承长段→截断 5s+告警（字数/空段仍硬失败；+0.05 容差浮点漏网坑）；4 测试+44 回归+R32/R33 headed 复跑绿；EXE 重建入位
- 2026-09-05(三十三轮·EXE) EXE 重建入位 dist：staging PyInstaller 增量（121s，identity=39e6682 Dirty=False、386 源文件、1343.0MB/15637 文件）→argv 开 webTheme 工程 120s 冒烟（存活+标题正常+缓存 713.3MB 稳定+干净退出）→frozen identity 复核（git 39e6682）→swap 换入→18s 冷启动复验全过；三十三轮九项修复随包
- 2026-09-04(三十三轮) API 使用链九项：401/重复弹窗/无反应=同一根因（key 写 provider-scoped 读全走 QWEN_ASR_API_KEY legacy 桶）→read_asr_api_key 统一五处读取（运行时 endpoint/工坊×3/弹窗/主页+persist）；已存 key 点使用不弹窗直接生效；key 弹窗预填+掩码+显示隐藏+测试连接（/v1/models）；MAI 微软图标+实心蓝底（icon_background 从未被消费的坑）+id=microsoft/mai-transcribe-2；「API转写」方案（api/off/api=块边界时间轴）；当前 API 三处可见（副标题完整 id+短形态折行）；详情 api 视角选中态（role=api 只查复核后端的坑）；词库定性=主页记忆显示、实际 run 不带；6 测试+103 回归+headed 5/5+agy 6.5→9.5；EXE 待重建
- 2026-09-04(三十二轮·EXE) EXE 重建入位 dist：staging PyInstaller 增量（130s，identity=bc54a50 Dirty=False、385 源文件、1343.0MB/15636 文件，sensevoice_worker 双位随包）→argv 开 webTheme 工程 120s 冒烟（存活+标题正常+缓存 698.2MB 稳定+干净退出）→frozen identity 复核（git bc54a50）→swap 换入→18s 冷启动复验全过；三十一/三十二轮全部修复随包
- 2026-09-04(三十二轮) 模型工坊在线 API 双修：API tab 永远空白=_model_roles 永不产生 "api"+API 卡混角色 tab→_browser_groups 部署模式分组（角色 picker 能力语义保留）；新增 MAI-Transcribe-2（openrouter preset 复用 OpenAI multipart）+ Qwen-Audio-3.0-ASR-Flash（dashscope_qwen_audio preset 复用 multimodal）两卡全链注册；Azure 通道=新协议 azure_transcription（api-key 头/api-version 查询放行/不发 model 字段）+三处白名单；agy 硬伤修：API 徽章挤截断→"在线"、长名标题两行折行、ElideLabel showEvent 重算；round32 测试 6+回归分批 120 绿+headed 8/8+agy 7.8→9.1/10；EXE 待重建
- 2026-09-04(三十一轮) 用户七项反馈全闭环：SenseVoice EXE 必败=frozen 宿主无 funasr+异常被吞成空（"30s 准备"=增量空跑）→sensevoice_worker.py 子进程路由+主力异常透传+spec 随包；词库复选行被 ModalHost 钳制压成切片+记忆默认勾选→可勾选下拉默认不选（agy 抓出 setModel 重置 index 显示矛盾已修）；快速分析 final delta 清空流式 provisional="识别完字幕消失"→分析稿最终带时间轴 cue 留工程（正式字幕不覆盖）+Qwen3 45s 片强制 ≤25s 切分；剪辑面板候选区常驻+低显眼分析设置折叠钮；证据一字一行=LLM 字符串拆字→四层矫正；为什么值得剪 13px 白字；FLV 字幕隐身=hideEvent 撤销+隐藏窗口期 window_activity 提交 NONE 无自愈→_ensure_renderer_when_visible（FLV 真机 hide/show 恢复实证）；round31 测试 6+headed 9/9+agy 三轮 6.0→8.3→9.2/10；EXE 待重建
- 2026-09-04(三十轮·EXE) EXE 重建入位 dist：staging PyInstaller 增量（149s，identity=5dce367 Dirty=False、382 源文件、1342.9MB/15631 文件）→argv 开 webTheme 工程 120s 冒烟（全程存活+窗口标题正常+webpack 缓存 482.3MB 稳定=主题内容未变全量命中无半成品+CloseMainWindow 干净退出）→frozen 进程内 identity 复核（git 5dce367）→swap 换入→18s 冷启动复验（存活+标题+干净退出+identity 一致）；二十九/三十/CLI 登录三轮修复全部随包
- 2026-09-04(三十轮) 剪辑对位+播放流畅七修全闭环：剪头后"剩 5min 是素材 0~5 分"+无法播放/循环/跳尾卡顿=同根因族（mpv 画布时钟=源时间域却被 override 成时间轴总长→保留段 seek 全被 _clamp_position 钳走+假 EOF 每拍误判）；修=mapped 序列画布时长回源时长、EOF 重播走 _seek(0) 映射、过末段暂停钉时间轴末、打开工程 restore_source_seconds 映射、_jump 路线预热域、seek 门控种子主轨用源目标（原 project ms 种子拒收观测 2500ms=播头冻结突跳）、pending 显示源→时间轴映射（原闪源毫秒 backward 35102ms）；headed 真 mpv 24/24（剪头 30s 落源 30.00/源位置全程不进删除区/播头单调 1.02x/跨切点 40→45 桥接播头连续 ≤183ms/重开恢复映射）、单测 9 新+回归 164 绿（存量失败 KI+stash 对照）；EXE 待重建
- 2026-09-04(二十九轮) 剪辑助手六项反馈全闭环：判断依据=弹幕聚类（gap≤60s，25min 弧=1 候选 1596s）+字幕语义双路召回（弹幕模式也跑，安静精彩段不漏）+低量高质弹幕准入+均匀流不伪造候选；NMS gap-merge 根治重复候选；上限 600→3600s+联动+LLM 长事件完整范围+跨段采样；"为什么值得剪"白话证据行默认可见（观众在笑/在惊叹/在说+时长换算+标题标点断句 18 字）；分析完自动收起（_refresh_data_mode 无条件 setVisible 叠回设置区根因→_apply_stage 统一舞台）；分析服务/模型下拉（QSettings+调用点 deepcopy 覆写不污染全局）+LLM 回退原因显式提示；13 新测试+回归=HEAD 基线（p63 两存量失败入 KI-15）、headed 12/12、agy 五轮 4.8→9.1/10 可交付
- 2026-09-04(二十八轮) 用户八项反馈全闭环：入场连闪=每 tick 重 configure→cue+stable_hash 幂等；下一条普通字幕消失=双根因（NATIVE 门选中耦合 cue_inside→audio_cue_inside+迟到帧复活 overlay）→web-live 会话门；Antigravity"登录失败"=模型后缀与 --effort 冲突（后缀在时省略）；Grok 默认最高推理；死亡搁浅重制 strand-timefall 枪灰+黑流体十装置（agy 9.1 PASS，Strand_Timefall.2byte-theme 导出桌面取代 Chiral_Port 金版+修畸形 </i>）；契约 H 色彩比例铁律 70/25/5+I 质感优先+美学 skill 落盘；AI 调整面板 v2（多行大输入框+占满高度，agy 8.0）；agy 子代理模式+截图竞态教训（grab 必须 re-show+断言）；组合测试 52 绿；EXE 重建本轮完成入位
- 2026-09-04(二十七轮) 特效字幕三合一：预览 ~10fps→28.5fps（worker 发 PNG bytes+常驻发布线程 bbox 裁剪双缓冲投递+PreciseTimer 33ms drain——Windows CoarseTimer 节拍对齐是最后一段；录制降级 120→40ms）；契约高级感规范 A-G+底板渐变硬门+sanitize 驼峰闭合修复+chiral-port 死亡搁浅金样例（agy 8.5 PASS，档案导出桌面）；工具面板 web cue 只留 AI 卡+重排（agy 5.5→8.0，作用对象行/唯一橙色主按钮/操作闭环上移/常驻滚动条）；agy 视觉评审 Skill 固化；组合测试 83/83+R20 headed 8/8+稳态帧无 publish_web_frame 画布丢帧 bug 修复；EXE=a2c7023 入位 dist（冷启动 120s 冒烟烘满 webpack 缓存 140MB+换入后 18s 复验，同时携带 CLI 登录轮修复）

- 2026-09-04(CLI 登录态管线全覆盖轮) domain_terms/断句二轮校验接 CLI 传输分派（识别收尾"缺 API 密钥"整轮作废根治）+模型发现预设错位（group 编辑器裸 dict 回落 grok_account→拉到 grok 模型列表）改覆盖层；分派不变量入 recognition.md；测试 7 新+回归 100+ 绿（KI-71 存量 stash 确认）；HEAD 516d11d，EXE 待重建

- 2026-09-04(二十六轮·EXE) EXE 重建入位 dist：staging 冒烟改 argv 开工程跑满 100s（首次 bundle 完整落地、缓存烘热随换入——不再留半成品缓存给用户首开）；identity=e666956、1342.8MB/15629 文件
- 2026-09-04(二十六轮) 启动黑屏两分钟根治：二十五轮"启动 2.5s warm"在新 dist（冷 webpack 缓存）=全量打包砸媒体挂载窗口+14s 冒烟打断首 bundle 留半成品缓存；修=warm 改"工程含特效字幕+媒体 READY 后 15s"（无特效工程永不 warm，单测三态锁定）+ensure/看门狗加 READY 门（恢复播头在特效 cue 上也不再砸挂载）+换入流程冒烟跑满 warm 窗口烘热缓存；探针：READY 0.9s/播放立即前进/renderer 仅 READY 后启动；单测 48 项+R25 6/6+R24 19/19 全绿

- 2026-09-04(二十五轮·EXE) EXE 重建入位 dist：staging PyInstaller（增量 ~156s）→冷启动冒烟（14s 存活+窗口标题正常）→swap 换入；identity=6cc2735 Dirty=False、1342.8MB/15629 文件

- 2026-09-04(二十五轮·追加) 新 EXE 六项反馈全闭环：死亡搁浅字隐形=CSS 少右括号吞 animation（补括号即好，探针 0.2123 恒定→0.199/0.212/0.148/0.001）→CSS 括号配对硬门+契约；重叠/压字/卡屏=门控丢尾帧+stop 残留复活+位置失联误判 churn→trailing-flush+清残留+UI 播头回退+水平触发看门狗；全程镜像=冷启动熔断+持锁→启动 warm+45s+停机检查；V1/V2 图标=GUI 解码饿死→QImage 线程解码；KI-14 推流静默→吞吐看门狗+逐帧拉取兜底；测试基建换合成工程（realproj 媒体失联+污染）；R25 6/6+R24 19/19+单测 4 新+回归绿

- 2026-09-04(条带预渲染轮·EXE) EXE 重建入位 dist：staging PyInstaller（增量 70s）→冷启动冒烟（14s 存活+窗口标题正常+干净退出）→swap_staged_build.ps1 换入；identity=a16c01e Dirty=False、1342.8MB/15627 文件、dist-staging 清空

- 2026-09-04(特效字幕条带预渲染轮) record-once→replay+时间轴铁律+Balatro 重建：播放模型改条带（recorder 唯一碰页 1x everyNth=1 录满 span+400、回放泵零页调用按播头取帧、512MB LRU、GLOBAL_PAGE_LOCK 串行录制、演示带条带化）；暂停=冻结/确定性回放/node 崩溃免疫/任意倍速即查即得；六根因闭环（play() 回卷 endTime 钳制、node idle 续期、页战争、冷 cue 镜像垫底+范围套用即预热+迟到 exited 防御、发布 30fps 门控、生成期三硬门）；Balatro 八物件重建（甩入摊开/筹码两排底板/花形灯珠/全息卡面/合拢翻面吸回，agy 8.7→镭射微调后复审过）；headed R24 19/19+R19 10/10、round24 单测 14+回归全绿、hub 白名单存量修；EXE 待重建

- 2026-09-03(剃刀/合并·追加轮2) 预览=提交单一源+长句完整换行：预览切点仍差一字的残留根因=release 重 snap+controller 再 snap 两遍独立推导（snap 不幂等，差几 ms 跨字符舍入边界）→release 直接发射 _razor_preview() 的 split_ms+split_at 删二次 snap（不变量测试锁定）；预览卡长文本省略号截断→卡随最长行增长（520~面板宽-24）超宽 TextWordWrap 完整多行显示（行=芯片+meta/整宽换行文本），合并卡同受益；headed 25/25、agy 9.5/10、测试 20 全绿、回归=基线

- 2026-09-03(剃刀/合并·追加轮) 用户实测六项反馈闭环：悬停预览移除（按住才预览）；半块演示移除（防"已切开"误会+短字幕消失，块保持完整只画切线+卡）；剃刀按下放宽到空白（最近 cue 锚定）+跨字幕动态重锚+空白松开可切；快捷键设置打不开=table 创建前调用 verticalHeader 的存量 bug 修复；合并工具默认键 M→B（存量 M 迁移）；预览/实际差一字=release 回退按下位置（亚阈值微调）→一律用最后预览位置；headed 23/23（探针乘 devicePixelRatio）、agy 9.5/10、测试 18 项+回归绿
- 2026-09-03(剃刀/合并响应性轮) 切分/合并/撤销 1-2s 冻结根治+交互重做：主根因=编辑后 350ms QC 全量重扫 1.3s（真实 976 cue 工程 5 路证据 difflib 对比，合成数据 38ms 掩盖）+次根因=ReplaceCuesCommand 4-6 次全量 deepcopy（60-113ms）→QC 时间桶索引+TerminologyRule 缓存+≤64 受集增量路由+风险缓存按 cue 增量；SpliceCuesCommand 稀疏命令（snapshot_cues=False 预校验事务，选择重映射"被移除→新结果"）；resolve_split 共享解析；剃刀按住拖动全高切线+双半块+大预览卡（防重影跳过原块）；合并锚点+拖动定向+两点配对（去除播放头误选回归锁定）；Shift+Q/W 波纹合并；headed 16/16（split 25/2ms、merge 22/2ms、undo 30/2ms）、agy 9/10、新测试 14+回归绿、4 失败=HEAD 存量（KI-11 补录）
- 2026-09-03(断句质量追加轮) 缺首字挂上一块末尾+长字幕折行：词中切点挪移与合并门解耦（651.7s"面对"被 MOSS 段边界切开、0.9s 换气>0.75s 旧门放弃→挪字修复允许≤2s 间隙，真合并仍受原门，锁定段不动）；回退舒适长度 FALLBACK_COMFORT_MAX_CHARS=12（13-16 字 MOSS 原句走词感知 DP 重切，云端语义 13-16 字不受限）；prompt 中位 8/软上限 12/切点必须落词边缘+反例；GROUP v59；真实数据全链路：>12字 197→0、词跨界 0、守恒✓；换包脚本 ASCII 化（PS5 无 BOM 中文乱码解析炸裂）并换入 ca1ae67
- 2026-09-03(识别召回质量轮) 重复段剥除+断句熔断+阶梯串+识别记录主题：断句 9/13 批次回退=45s 超时×熔断连锁（同传输 polish 136s 仍成功实证）→批次 10条/1800字+timeout 120s+timeout 不计熔断；"1秒几十字"=MOSS 同说话人长段部分包含短段（7 对，全有全无去重漏网）→cue 碰撞 0.35s 阶梯串（42.9 字/秒+整段重复）→_strip_partial_duplicate_covers（LCS≥6+时间邻近，真实数据 7→0 重复对、守恒验证）+normalize 阅读率护栏（真实数据重建 0 条 >12.5cps，修复前 30 条）；识别记录页接 retheme+token 映射（slate 像素 41,52,58）；缓存 firered_primary 11/timing-v10/group-v58；守护 9 项+回归绿（module_layout 剩 KI-11 存量）
- 2026-09-03(识别管线轮) 云端预检+Grok 登陆校对+仲裁提速+探测防挂死：grok_account 用户 polish 必炸（grok_cli 传输从未接通管线侧，HTTP 密钥校验误杀，30 分钟转写作废）→polish 接入 provider broker（CLI/HTTP 分派，HTTP 不变）；check_runtime 云端预检 t=0 快速失败（缺密钥/未登录可行动指引）；仲裁热点（音串 LRU+按值缓存+按槽位投票）8 分钟静默→秒级+进度输出；torch 探测 communicate 排空永久挂死→手动 pump+杀树+有界 join；重试失败项配置类失败引导打开 AI 面板；守护 13 项+回归绿，KI-11 补存量失败 1 项
- 2026-09-03(二十三) 跨 cue 换绑根治冻结+效果范围双模式+motion 联动：provider 闭包绑死 cue=跨 cue 自毁每条重载（间隙无帧"预览卡住"根因）→动态换绑（出界先换绑播头新 web cue）；效果范围下拉（特效字幕元素集中字幕带默认/全画面动效大出入场）；motion 联动条款（装置物理联动+反"下弹入左→右弹"套路）；用户真主题实证丰富度门生效；round23 3+回归 65 绿+headed 8/8
- 2026-09-03(二十二) 换字快速路径+丰富度/框结实度硬门：换 cue 整页重载 1-2s=入场丢帧根因→__2byteSetCue+内嵌模板+live_text（换字 ~50ms，cue 切换首帧 0.56s）；承诺核验管不了写太少→≥4 物件+≥2 infinite 硬门；透明被泛化到框→plate alpha<0.55 拒收（玻璃豁免）+prompt 透明分治；JS 正则 
 被 Python 转义=驱动整块失效坑；headed 8/8+回归 77 绿
- 2026-09-03(二十一) 透明背景根治+冻帧自愈+承诺机械化：白背景三层根因（screencast 未持久 override/主题不透明舞台/两条路径 alpha 不一致）→持久 override+生成期拒收+播放态 alpha 锁 0.005；冻帧四源（ready 挂死/推帧停滞/暂停拖动不重发/早退拦重建）→60ms 封顶+停滞看门狗+目标变化重发+分支上移（重播 15/15）；CONCEPT 类名承诺逐一核验（缺一拒收，不追溯存量）；headed 7/7+回归 71 绿
- 2026-09-03(二十) screencast 30fps+生成自由度+自愈：CDP 截图天花板→推帧管线（__2bytePlay 自由播放+漂移重同步+暂停种子帧+screencast 先于 scrub）21fps；live 抢占 still+首败重载+3s 看门狗（重播 15/15）；出场 span+400 空帧+exited 隐藏；Grok 首版被 var(--wt-color 子串拒收→保守化（复现实证）→放宽+重试保创意+CONCEPT 承诺清单+预算翻倍+历史不清空；headed 6/6+回归 91 绿
- 2026-09-03(十九) 视频层真身实时化：稳态=镜像（renderStill 追不上播放）→ Live Web Preview（node live_set/live_frame 常驻页+CDP 截图复刻 remotion 参数形态+Worker 泵 ~10fps）播放/暂停/拖动全程真身（headed 11/11 采样+10 帧实证）；演示带切 live（<2s 首帧零批量）；sub-visibility 抖动（seek 双路径）150ms 消抖；反克隆契约（删金样例参照+方向库+{{words}} 嵌套拒收+粒子不压字）；round19 6+回归 99 绿、headed 10/10、视觉 9/10
- 2026-09-02(十八) theme-first 外观+DOOM95+AI 字幕工坊：黑字三层根因（快照覆盖 token/TSX 改写字体栈/契约无自带外观+渐变字叠 text-shadow=Chromium 黑字）；theme-first appearance 五路生效（快照/TSX/预览 worker/档案 HTML/镜像）；内置 doom95 重制（俐方体11号像素字+枪灰渐变+红泼溅+绿 CRT HUD 框，agy 9/10）；契约十节+APPEARANCE 必写；AI 字幕工坊（对话式二修+演示带+范围+档案，画布双击/W4 卡/AI 面板三入口，agy 9.5/10）；修 W4 卡从未可见真 bug（挂死卡+isHidden 谓词掩盖）；round18 6+回归 89+17 绿、headed 12/12
- 2026-09-02(十七) 压制分段并行+演示带30fps+审美：假"剩2秒"=Remotion ETA 失真→自算；分段活动窗（4145→3060 帧）+≤4 路并行+段缓存+多段 overlay 链（e2e 36.2s 缓存命中/agy 验帧）；演示带 72 帧渐进（首帧 4.3s）+占位文改 ABC123；播放网格 10/5fps（"1秒一帧"根因=尾部稀疏）；契约四项丰富度拒收条款+Doom95/GSAP 参照；生成器解包笔误（_a vs a）教训
- 2026-09-02(十六) 特效字幕真身接管+演示带+样式面板 AI 修改：parity 门对 web 主题语义反了（镜像否决真身，bbox_center_delta 0.317 实证）三连修（旁路+同键 LIVE 不降级+阶梯自愈）；storyboard→单条 62% 裁切演示带 24 帧循环；样式面板特效字幕调整卡（意见模式+范围批量 refine+套用全部）；默认 grok_account+探测 20s；要求框两行+route 显式 web；8 单测+46 回归+headed 9/9+agy 读图（演示带/样式卡/视频层）
- 2026-09-02(十五) AI 字幕六项收敛：stall 看门狗误分类根治（"已取消"→超时回退+原因保留+取消落 trace）/CLI stderr 转事件/HTTP SSE 流式（deepseek 有真输出流）/压制"卡死"定性（462s 完整复跑成功，用户 31-44s 放弃+静默期无 ETA）→帧进度+剩余时间+首渲预期提示+300s 停滞看门狗+进度落 jsonl/应用范围（当前/说话人/全部）/storyboard 17 帧持续动画（worker 2s→3s 帧界修复）/`.2byte-theme` 档案（纯浏览器可播动画+JSON，导出/导入）/AI 迭代修改（自然语言改主题，失败保留原稿）；12 单测+77 回归绿、headed 真项目 16/16、档案 headless 像素差 21 万实证动画

- 2026-09-02(十四) web 主题应用链+倍速三源：UnboundLocalError 网格量化顺序（字幕消失根因，4ff6bef 起）/pending_web_theme 按钮链/三帧 storyboard/LIVE 离线程渲染（455→32ms）+像素预算/reveal 85%-30% 余量（跳变 35→2）/≥2x 预取降级/轻量跟随选中（暂停补水合）；新增 5 回归测试，单文件全绿（组合崩溃=KI-6 类）；headed 真项目 9/9+GLM 读图确认

- 2026-09-02(十三) 三根因三修：草稿卡死（NameError 吞 slot，自四轮 9535b3d 起 100% 复现）/EOF 黑屏（片尾半开区间误判 gap→应用主动 stop mpv→idle 拒收 seek；恢复分支 `set` 布尔被拒连吞主命令——尾部 keep+同路径重挂+set_property 三层修，headed 真机 14/14+GLM 读图）/倍速拍频（10/32ms 交替→常驻 20ms 定时器，50.0Hz/stdev 0.9ms）；+7 回归测试、118 项套件绿；既有失败两项 HEAD 复核确认与本轮无关
- 2026-09-02(三) EXE/收尾轮：EXE 重建成功（1342.6MB/364 文件，Dirty=True 含全部新功能，启动冒烟过，logo 恢复——上次失败 -Clean 半删 assets 是 CC 占位根因）；deepseek 401 根因=共享 DashScope Key（报错文案已改明确）；门禁消毒 7 处等价重构（35→28，剩余全在 vendored/.venv/C#，待用户停用插件后提交）
- 2026-09-02(二) 反馈轮：定位用户实测=旧 EXE；R1 应用范围立即重套（根因：切范围只刷新不套用）、R2 stream-json 流式进度（双 CLI 归一化，43 条实时消息）、R3 ===分节=== 协议（HTML/CSS 免转义）、R4 删本地备选、R5 连接测试 45s、R6 特效字幕库浏览器（真预览+范围套用）；65 项回归绿；grok 流式 e2e 49.2s；R8 EXE 重建受阻于应用运行中
- 2026-09-02(一) Agent CLI 内置化 + Web Visual Theme 轮：登录无头化（URL 应用内/自动收尾/控制台兜底）+ **KI-4 根治**（CLI 管道死锁→分片 communicate，agy 22-44s）；Web 主题管线（web_theme 契约消毒/StyleRecipe.webTheme/TSX currentTime scrub 运行时/AI 直出 HTML+CSS/渲染路线选择器）；金样例 Balatro 视觉验收全过（入场/出场/像素差分/GLM 评审）、真实 agy e2e 31-44s 8.5/10；新增 18 测试全绿+回归 100+ 绿；KI-13 隔离后 248→35（选项见 KI 条目），提交仍阻

- 2026-09-01(深夜) Pre-Feature Closure 轮：语义裁决 13/13 明确（0 UNKNOWN/0 产品 bug；9 修绿 7 文件、4 项同族 C 推迟 AI-V4 fixture 重建）→ 套件 164/179；Mimosa 门禁刷新穷尽（官方扫描 215 sealed；残余=插件进程内存 KI-13，docs/tests 留暂存）；下一里程碑判定 0.2.0 Release Readiness（active plan 已建）；T1 P1-05 验证已修+回归锁定
- 2026-09-01(晚) 基线固化轮完成：Baseline A+B（8 提交，HEAD ccf63b5）；1649 测试分文件全量；10 测试文件修复转绿；孤儿审计模块 ×5 删除；发布卫生门转绿；核心生存冒烟 6 步通过；EXE 重建+frozen 身份审计对齐（0.2.0/ccf63b5）
- 2026-09-01 工程文档治理轮：AGENTS.md/PROJECT_STATE/架构三篇/ADR×4/VERIFICATION/KNOWN_ISSUES 建立；67 份历史报告归档；两套编号轨道定案
- 2026-09-01 P9B + P24/P24B/P25.3 系列源码层收尾；EXE 未重建
- 2026-08-31 P9A-R7/R7.1/R7.2：真实 GPU 推理、numpy 打包根因、ASR schema v2 冻结；R8 清理
- 2026-08-30 P9A-R1..R3：Build Truth 规则、最终用户门、0.5s 回跳根因
- 2026-08-29 P8C-R4..R6 + GROK P9A 设计系统
- 2026-08-28 P8C/R1..R3.1：生产集成、真人回归关、Provider Profile 唯一事实源
- 2026-08-27 P7.4B..D + P8A/B：打包真实工作流、创意引擎双编译器
- 2026-08-25..26 P7 审计 + P7.1..P7.4
- 2026-08-23..24 CODEX 接管审计 + P6.2..P6.8
- 2026-08-23 GROK46-P5..P6.1
- 2026-08-22 GLM53-P0..P4
- 2026-08-18/19 P22 RC 冻结 + P25.2.6
- 2026-08-13 全库审计闭环 + 环境锁 + DEEPSEEK/GROK 复审
- 2026-08-02..15 早期产品轮

- 2026-09-06(UI Recovery Chunk A)：字体恢复与headed证据完成；正文Microsoft YaHei UI Regular 400、标题/模型名Source Han Sans SC Heavy 800。字体4/4、presentation6/6、theme4/4；曾遇审批stream disconnected，后已提交49cafc8；BM-02=verified-headed，不等于真人验收。
- 2026-09-06(Recovery Session 6)：2d47242按钮层级/前景、9734f2e导出字段/固定底栏、740dbc5 V2原生呈现；67项不同回归通过，warm/slate UI与真实媒体V2真屏复核通过，两份实施plan归档。EXE仍待重建验收。
- 2026-09-06(Recovery Session 7)：按用户要求重建dist/2ByteASR/2ByteASR.exe，隔离frozen冷启动及构建指纹核对通过；旧包备份tmp/ui-recovery-exe/run-20260906-223429/previous-build。构建日志/首屏/指纹在同目录，等待用户验收。公开发布卫生门仍有既有round46验证脚本本机路径问题。

- 2026-09-10（Stage9）：e2ce52c/20c1b9e，99定向门、受控8次HTTP与7/7零请求缓存复用、一次独立包及冻结自检/Build Truth通过；2项旧fallback失败和首次兼容测试隔离证据缺口保留。
- 2026-09-10（四回归与无角色V3）：6846a06/f9cf641/c082108，冷启3次、三DPI表格、毫秒LOD/15真实PTS、34.033秒交接、唯一包187入口门/Build Truth通过；三静态稿与评分就绪，待用户选择，长MOSS交叉4组仍需独立复核。

<!-- 9月16日分阶段状态已汇总到本页当前快照与 completed plan，避免旧“尚未完成”覆盖最终验收。 -->

- 2026-09-30：支持入口源码交付；用户级永久隐藏、37项回归与真实主程序175%/250%三语五主题和重启验证通过，EXE/Setup未重建。详见上述支持入口完成计划。


- 2026-10-01：原私有仓库首次公开准备完成；r2独立候选、实时远端对象与备份影响表齐备，公开及历史操作未执行。

- 2026-10-06：MOSS完整任务单上下文，实际223.296s冷任务1/1/1及缓存0/0/0、114工程回归和完整冻结/窗口签收；身份与重叠质量仍待人工标注，日常未替换。
