# 2026-10-01 macOS 创作者桌面实验与 Docker 退场

## Goal
接续完整 0.5.0 repair 工作区，撤下 Docker 产品入口，完成 Mac 原生桌面准备与有边界的真实 arm64 构建；交付准确能力、产物及更新后的有限公开源码候选 C。

## Non-goals
不重选 GPL，不重审历史发行，不调用云端 AI，不处理 Windows VM，不重打或覆盖已封存 Windows Setup，不改变仓库可见性或发布 Release；不删除旧 refs/70 次 Actions，不扩展 Docker/Linux/Intel/universal2。

## Acceptance criteria
- Docker 专用输入逐件 SHA 归档并退出当前产品、发行与 C；第三方配方和桌面共用模块保持。
- Mac 用户通过模型工坊准备固定 SenseVoice CPU，具备取消、重试、真实阶段、runtime 登记；不需要终端工具。资源与用户目录分离，云端密钥仅本次会话或安全存储。
- Finder/Dock 初始化、标准快捷键、中文/日文路径、单音频所有者和预览边界有代码及定向验证。
- 原仓库 private、触发器、免费计算/存储额度先核对。仅免费状态明确时推送已审阅准确源码/最小手动工作流并执行一次 macos-15 arm64 单 job ≤60 分钟；不重跑。
- A 原生构建、B 解压移动启动、C GUI 准备真实中文识别、D Home→Studio 编辑/导出、E 内嵌预览/同步/特效、F 人工与硬件分别报告，不扩大验证结论。
- 真实 .app 才生成安装 ZIP，保留失败日志与准确阶段；无产物明确无产物。
- 普通用户说明与开发构建说明分开；README 主体和演示保留；更新 C、HANDOFF、SHA256SUMS、新增远端对象台账。

## Current state
本轮有边界的一次执行与交付已收尾；Mac.app尚未生成，B—E仍未完成。新有限C已实际封装在releases/0.5.0-desktop-20261001-r1，2470载荷/2473条目，ZIP139273862bytes/SHA009d96a027bf7d73f9da3a29442d8f8c910a14ca1523c6ed6c4ca65f36a192ff。审阅源码f6ff6863684f3dad7c245dc4571af4668a399297逐件原始Git blob与候选来源相同；公开副本变换另以清单SHA绑定，真实CI仍596bc062。36变化/15新增/13从旧C移除（12旧Docker成员+1内部VM说明），13专用Docker路径全禁止进入新C。139入口链接通过，CRC及每ZIP成员SHA回验，旧Setup/C保持。

基线 Setup SHA256 7355387ed5b099e701a6296b4f7186b72f23381d07d33741eba76e8313ba01f9；旧 C 920998d5e67e4db9f164a2bebd544a9c290f842bb719beac5e93b1d774f4e8d0。两者封存不覆盖。完整开发 HEAD 9e2e632a，repair 审阅分支最后事实提交 395cb7fd；原工作区/index 保持。已有 Mac 原生脚本、锁与手动工作流，但没有原生运行或 .app；Cocoa 外部窗口是过渡，不是内嵌预览。

## Tasks
- [x] 引用检查、Docker 产品撤下与内部归档。
- [x] 工坊原生准备、启动/会话密钥/标准快捷键代码及定向回归；原生验收另列。
- [x] Mac 预览、构建搬移检查与同 job 桌面验证入口；真实原生结果另列。
- [x] 远端 private/触发/免费额度核查与唯一一次 CI 最终失败结果/真实回执已保存。
- [x] 受影响既有回归、139三语/本地入口链接与新 C（2470载荷/2473ZIP条目，SHA009d96a0…192ff）。
- [x] 分层交接、状态/架构/计划收尾与本地里程碑提交；Mac程序未完成的层级明确保留。

## Verification strategy
Windows 定向既有回归按文件 offscreen，保留 repair 测试，不将其代替 Mac runtime。Mac CI 先构建并保全 .app，再执行搬移启动、单模型 GUI 与 Home 流程；精确源码 SHA、native inputs、Mach-O/签名/ZIP 链接权限、日志与逐层结果留存。人为输入法/听感/MPS/硬件无实证则未验证。

## Decisions
此前用户允许拆成独立任务并行；继续已有 Mac 与 Docker 子任务，root 负责免费额度、预览/构建/CI 和 C，不新增产品方向。Docker 退场不改写已完成测试为失败。云端额度无法确认时只阻塞云端步骤，本地实现与交付继续。

## Findings
2026-10-01：完整最新用户附件已读取。既有工作流仅手动 dispatch、60 分钟、原生 macos-15；需要实际核对远端与免费额度，不凭旧状态启动。

## Progress
2026-10-01：开始引用检查及既有 Mac 实现复用，尚无远端写操作、CI 或新的 Mac 产物。

2026-10-01 里程碑：13 Docker 专用路径逐SHA内部归档（62件含历史回执/修改前副本）；三README仅平台入口、三选择脚本撤下。第三方Docker/媒体编译配方和9共享模型链文件保持。GUI Mac原生uv/Python/pip固定SHA、自有CPUrequirements与8关键wheel实际report门、取消/重试、runtime登记、会话密钥、Finder启动/进程分流落地。Mac factory采用Qt真帧内嵌和标准快捷键，Windowsmpv保持；56定向回归、Windows headed真帧28项通过（不是Mac证据）。Root另21平台/交付合同、9GUI准备、39AI/剪切回归通过；环境扩展旧夹具7失败保留，封存repair baseline复现两类，未改旧断言。App先ZIP保全、解压Unicode新路径/权限链接/签名/LaunchServices最小PATH及独立GUI模型→Home检查准备。远端GET仍private，70旧Actions/0artifacts，无运行；账户认证UI：GitHubFree，当月0/2000min、0/0.5GiB、Actions预算$0 StopusageYes，未改变预算。旧CI任意push，release仅v*tag或manual；拟只临时暂停ci.yml，源及最小workflow推送后恢复。一次标准Mac≤60min、artifact≤4GiB/1day与不上传runtime/model的门已准备，尚未dispatch。

## Blockers
本轮收尾：一次CI授权已用完，无自动重跑。计划转completed仅表示本轮路线更新、一次执行、失败证据和有限C交付完成；Mac程序及A—F未完成层级继续在KNOWN_ISSUES/分层状态保留。下一轮需要明确新的单次原生执行范围，先审阅本地媒体门修订、准确登记、复核免费额度，不恢复Docker/VM或重用LLM额度。

原生构建因runner FFmpeg9.0.1_1/mpv0.41.0_9与锁9.0.2_0/revision10不符，在PyInstaller前停止；没有.app，B—E未执行。MPS可用/tensor通过，整模型/视频硬件没有执行。仅本地补安装前刷新API/版本/revision/bottleSHA门及早期输入回执，9测试通过，未追加远端修改或第二次CI。下一次原生执行需重新限定准确源码/工作流及新的单次授权，不能重用本轮一次授权。真人Mac/IME/听感及长任务仍无条件。

2026-10-01：新私有源码分支 `codex/macos-desktop-0.5.0-20261001` / `596bc062d1e7c0f72508c8edcb60c0fbbe965eb2`；main `fbc02c516c0a7ad360aa9a72883d582f0e066d3e` 仅新增手动工作流，旧 CI329072173 已恢复 active。额外调整工作流继续执行独立验收的提案被自动审批拒绝，未写入远端；继续采用已登记原版本。CI dispatch 首次亦被审批拒绝，用户随后在本聊天直接确认，唯一一次接受请求，guard 防重复；run36875057224 / attempt1 / job110412238424，正在原生 CPU 依赖准备。原生结果待回执，未生成或宣称 Mac 包。

2026-10-01 最终原生里程碑：run36875057224 / attempt1 / job110412238424于14:18:39UTC结束failure，实际macOS15.7.9/arm64/Python3.10.11。CPU关键wheel实际SHA、pip检查、原生导入通过；38测试通过2合理平台跳过，原生Qt slot警告原样保留。MPS可用/tensor通过，不等于模型推理。Brew旧媒体输入触发构建锁，Node/Chromium/PyInstaller均未开始，无空安装ZIP/DMG；后续步骤skipped。artifact11168791260的1196341bytes原始ZIP与API摘要SHA566f3849b99aa0ed9cfc4a18e7fda38af8943027ff541c49c994e4de635edd32相同，6件实际回执1193755bytes逐SHA通过，私有日志6492f4d2…873a。Docker长期私有副本75件744263bytes逐SHA保存在C:/Users/12/2ByteASR-Private-Archives/docker-retirement-20261001。首个本地里程碑6026a8af保持原HEAD/index；随后修订只本地9测试通过，最终交接/C将区分已测试596bc源码与新文档/媒体门。
