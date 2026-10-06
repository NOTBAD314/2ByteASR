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
进入时数百 tracked dirty/untracked 项，git status 已检查；日常根启动器→dist/2ByteASR。RTX5070Ti 16303MiB，总空闲8052MiB（瞬时查询）。MOSS full-context 活计划需核对当前新增实测，不撤回其实现。

## Tasks
- [x] 官方来源核验与固定清单/许可，保全本轮编辑前文件。
- [ ] 核对并完成 MOSS 前置独立验证。
- [ ] 两种 worker 环境/下载/独立健康状态。
- [ ] 全局身份与连续流主转写适配、任务/缓存/报告。
- [ ] 工坊家族版本/来源设置/许可确认及关于三语。
- [ ] 定向测试、真实离线推理/资源检查、正常 UI/Studio 与冻结入口。
- [ ] 文档、源码交付增量、精确提交与验收表。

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
