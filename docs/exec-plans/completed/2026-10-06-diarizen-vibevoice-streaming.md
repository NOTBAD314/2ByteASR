# DiariZen v2 / VibeVoice-ASR-Streaming 桌面接入

## Goal
接通独立 DiariZen v2 身份分析、同一家族卡的 VibeVoice Streaming 1.5B/7B 主转写，以及统一许可与 0.5.0 源码交付增量。

## Non-goals
不接 Community-1、不新增其他模型、不恢复 Docker、不公开/推送/发布、不覆盖封存包和用户数据。保留 MOSS 单次整段上下文及当前 dirty 工作区。

## Acceptance criteria
- 官方代码/检查点/辅助组件固定 revision、文件与许可可追溯，离线 worker 不隐式下载。
- 工坊一张 VibeVoice 家族卡，两个独立安装状态及任务快照；实际选中版本决定推理、缓存与报告。
- DiariZen 默认关闭，绑定 revision 的许可确认；完整音频全局聚类，逐段身份依据/重叠待确认，不复制文字。
- 主模型原生 speaker、真实时间精度、术语和现有对齐链贯通 Studio 保存导出，人工保护保持。
- 每个检查点分别记录注册/下载/环境/加载/推理/质量，资源阻塞不当成功；源码/冻结及 UI 实测分列。
- 关于三语及许可/Source delivery 元数据一致，GPL 正文及历史分界不改，旧产物保持。

## Current state
2026-10-07本地实现及可执行工程验收完成。完整独立候选`releases/local-optional-models-20261007/2ByteASR/2ByteASR.exe`，日常不提升；DiariZen/1.5B源码和冻结实际加载推理/保存导出通过，7B完整下载/环境通过、真实显存检查BLOCKED。人工声学质量、Mac及其余未执行矩阵明确留存，不当工程fixture为质量签收。进入时数百tracked dirty/untracked项已保全，原MOSS任务独立签收。

## Tasks
- [x] 官方来源核验与固定清单/许可，保全本轮编辑前文件。
- [x] 核对 MOSS 前置独立真实源码/冻结/缓存/UI验证，不覆盖其候选。
- [x] 两种 worker 环境/三检查点完整下载/独立健康状态，7B资源阻塞独立列明。
- [x] 全局身份与连续流主转写适配、任务/缓存/报告。
- [x] 工坊家族版本/来源设置/许可确认及关于三语。
- [x] 定向测试、真实离线推理/资源检查、正常 UI/Studio 与冻结入口，失败/未执行分列。
- [x] 文档、A/B/C源码交付增量、隔离提交与验收表。共享dirty文件不整文件提交。

## Verification strategy
新证据和隔离测试数据只在 tmp/optional-models-20261006；官方公开资料只读核验。Qt分文件offscreen，UI需headed原图；既有日常与历史包不变。大版不借小版结果签收，无标注素材不报告声学准确率。

## Findings
官方VibeVoice代码1541f590c7099820f10ea012f48d2399282df69f；Streaming1.5B4262d23d8a539a6530cf64fbd0b1751ef9a30853、7B60d858b518b4e19d404af3737f848fc185b30177。DiariZen代码844f5555b0a98acd0931511fc641a8c5b8ba92c7、v2权重027b3e221b9d81dce2be794084f1dbd3ba2da403。普通sandbox网络代理拒绝，官方只读请求已经正常审批执行。web读取404不能代表模型不存在，官方API已确认两版本存在。

## Decisions
沿用现有模型/任务系统，不重建体系。依赖源固定后才接真实接口；不根据HF自动示例猜API。

官方连续流的文本只有块级范围，未提供字级概率；只在 FireRed 真词序完整匹配主稿时接受其声学边界，其余保留块范围并待审。DiariZen 逐段归属只有整个文字单位得到单一身份充分覆盖才确认；重叠/不足不作覆盖时长投票。原生尾部滑窗超过真实音频时保留 raw RTTM，并记录裁剪。

## Progress
- 初始：读取完整用户附件、项目状态/导航/活计划入口及相关架构/验证；明确保全边界。
- 固定源码、检查点及辅助 WeSpeaker/PLDA、完整文件 SHA/大小和独立许可写入共享 manifest/既有锁。完整上游原文保留，原 GPL 未编辑。编辑前24文件 SHA 与副本在 tmp/optional-models-20261006/before。
- DiariZen v2 主/辅助模型完整下载校验；独立 Py3.12.10/Torch2.11+cu128、固定 fork 从源码构建、uv pip check 107包兼容。r3缺psutil、r4 Lightning weights_only、r5尾部padding失败原日志保留；r6真实离线推理PASS（24.84秒含启动，18秒输入，2原始身份/9区间，2处重叠），完整 RTTM 和原始/裁剪区间保留。未据标签数量宣称声学准确率。
- VibeVoice 1.5B完整5,644,395,930B下载；独立58包pip check通过。第一次真实离线加载及单连续会话7块完成，尾部flush保留；18秒测试主文字/原生身份/unknown概率/块级范围记录，原生输出含[Music]，尚待质量听审。新源码衔接的正常队列/Studio验证运行中。
- 7B首次官方第三分片暂时失效；带download参数的固定URL HEAD200后沿既有管理器续传，完成分片不删除。独立结果待记录，不使用小版签收。
- 工坊单卡、查看/使用版本隔离、Home picker联动、来源选择、首次许可取消/同版静默、关于许可两层及原文入口实现。新协议/归属/卡片/关于15项通过（tests-r3.xml）；不是模型推理证明。定向回归分文件运行，MOSS16项通过；工坊一个旧qwen_api目录断言失败需基线复核。
- 已核对 MOSS 原任务 source18秒和223.296秒真实单上下文、15/16项及固定113项回归证据，整段worker与官方内部特征分块保持。旧中间冻结及最新f18e冻结完整流程是不同证据；最新 frozen-full-final 当前因工程owner保存护栏失败，不能称MOSS完整冻结交付已完成。本任务不覆盖原日常dist或封存产物。
- README中英日、PROJECT_LICENSE、第三方声明、构建与Source delivery新增可选模型章节，保留原A/B/C与历史结构。本轮没有新Setup/Mac/远端Release，权重只在隔离tmp测试根，不打默认包。

## Blockers
7B实际参数显存最低17,348,043,714B > 总显存17,066,033,152B，独立BLOCKED；下载SHA/58包环境检查通过，真实推理未通过。Mac和人工标注单人/多人/相似音色/重叠质量尚未验证，不能以协议fixture或标签数签收声学质量。

## Latest milestone
- 新适配/固定上游与环境已以710043aa提交；共享dirty代码精确增量保留，不覆盖他人未提交工作。
- 正常18秒队列107.517s、9cue工程保存通过；未知概率/精度与speaker evidence在仲裁中被丢弃的问题已经修订并过47回归。新增长块/术语大小写测试17项，加MOSS17项共34通过。既有工坊qwen_api断言在本任务before副本复现失败，未修改旧断言。
- 223.296秒前三轮失败：字级护栏要求单位、分区调用递归、DiariZen新缓存stage未登记。每轮保留原始日志/报告；分别修订，第四轮真实队列运行中，不称最终通过。
- 7B完整17,359,817,208B权重文件SHA通过；独立环境兼容。large-offline-r3真实worker读取tensor头计算BF16最低量后拒绝加载，失败/资源回执明确BLOCKED。r3准备脚本遇网络代理失败另存，不删除r2成功环境证据。
- 正常MainWindow三语/单卡/版本查看/取消确认/关于身份通过。r1审计About定位超时保留；r2检查原图发现新卡无基准区挤宽，r3隐藏无可比的卡片基准区并重新截图。关于原文入口补充滚动后实点验证，最终冻结审计待执行。
- MOSS前置独立计划已完成：source-final Source1e652727…/1101、EXE8e29cfb6…a9db1，冷任务1/1/1/163cue、缓存0执行、BuildTruth0错和正常UI已通过。复用其证据，不覆盖日常或重新宣布声学质量提升。

## Final acceptance — 2026-10-07

前述Progress/Latest milestone保留过程时点，最终事实以下文及实际回执为准。

| 验收项 | 结论与真实证据 |
| --- | --- |
| 固定来源/完整依赖/断网 | 三检查点+WeSpeaker/PLDA完整文件SHA、两个固定MIT代码树、107/58包哈希环境；实际worker断网，没有隐式辅助下载 |
| DiariZen完整任务/归属 | 18秒r6与223.296秒源码/冻结实际成功；冻结105raw区间、local4/global20分开、RTTM与padding裁剪保留；逐段保守身份依据、重叠/无文字待审，无复制补词 |
| VibeVoice主转写 | 1.5B真实源码/冻结一次77块连续会话，native speaker/session_complete/tailflush/配置派生及原生块范围；最终owner VIBEVOICE_1_5B、FireRed measured words辅助，不回退MOSS |
| 7B独立状态 | 完整17,359,817,208B/SHA与环境PASS；真实BF16最低17,348,043,714B超GPU总17,066,033,152B，加载/推理BLOCKED；1.5B不代签 |
| 工坊/关于三语 | 正常源码与最终EXE单卡/两版本、查看与任务分离、动作在viewport、首次取消无记录、构建信息与完整许可原文实点；迁移后三语再次通过ui-1791304137424799600 |
| Studio剪后输入 | 原片10–16s/50–56s生产snapshot/render生成12秒，冻结正常队列两worker均192000样本、同PCM SHA；生产attach保留剪辑图/任务本地cue，源工程未改 |
| 保存/人工保护/导出 | 冻结150cue实际工程文字/时序/重叠、人工名字颜色/三组style位置、8份combined/per-speaker SRT/JSON通过；位置API编辑后走正常GUI保存，不冒称拖拽验证 |
| 取消/卸载 | 真加载中/首真实块后取消均无残留；生产卸载7B完整hardlink克隆，另版/主权重/共享环境保持，独占0/观察+4096B，非物理17GB回收 |
| 定向回归 | tests-final-r4新集成19PASS；tests-final-r3定向61PASS（含MOSS17，重叠不累加），before工坊qwen_api断言同样FAIL保留 |
| 冻结/配对/保护 | Source7966a7bf…71b595/1386、EXE490d53b7…080cec；BuildTruth前/推理后/迁移后1369raw/586compiled/7inputs/8assets errors0；整目录17556文件/1957012054B移动逐SHA零差异；旧Setup/B/C/日常11产物符合原SHA |
| 许可/A/B/C | GPL/0.2.6-test.3原边界、独立MIT/NC/CC及完整研究表述保留；A固定完整输入，B实际配对16891解包文件，C独立2885增量范围/继承r2理由；无权重默认打包、无新Setup/Mac/公开发布，组合与原生源码缺口未关闭 |

源码223.296s任务154.650s/136cue、冻结155.648s/150cue不能当正文确定性/质量改善。实际输出含[Music]/[Applause]及chunk待审，未以0概率冒充未知。通用完成页geometry两DPR审计仍FAIL（studio-source-r2/r3）不扩修；早期字级护栏/递归/cache stage及初冻结漏MIT上游公开wav失败原记录保留，最终修订完整重建实跑。标准build两次因活输入变化拒绝，最终freeze_final.py从已验证预编译材料/最新完整固定源码执行原spec/PyInstaller，恢复路径与全输入清单保留。

**UNTESTED / 外部后续**：Mac；人工标注单人/多人/相似音色/短插话/两三人重叠、分人/漏词质量与官方demo对照；7B硬件满足后的真实推理；并发任务端到端、下载中UI取消全生命周期。协议fixture只证明契约，不替代以上。正式再分发及既有原生完整对应源码条件仍待确认，用户允许这些部分如实列阻塞/未执行。没有剩余可在当前硬件/素材范围签收的声学质量结论。

完整交付：[README](../../../releases/local-optional-models-20261007/README.zh-CN.md)、[BUILD_VALIDATION](../../../releases/local-optional-models-20261007/BUILD_VALIDATION.md)、[模型资源/日志入口](../../../releases/local-optional-models-20261007/MODEL_VALIDATION.json)。源A/原日志在自有tmp隔离根保留，配对B文档保持构建时点，后续验证独立记录。
