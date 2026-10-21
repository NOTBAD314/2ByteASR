# macOS 媒体固定取得与第二次原生构建

## Goal
从完整可信私有输入固定新的追加提交，修正媒体取得/安装身份的一致性；在当次免费额度内执行用户新授权的一次 macos-15 arm64 CI，优先保全真实 app、ZIP 和搬移启动证据。

## Non-goals
不恢复 Docker/VM，不重打 Windows，不调用云端 AI，不更改 GPL/公开范围/旧 refs/Release/可见性，不强推，不自动重跑。

## Acceptance criteria
- 首次失配的确证与推测分开；固定官方配方/bottle 输入及差异可审阅。
- 安装消费选定配方，校验归档 SHA、真实 keg/receipt、PATH/真实路径/执行 SHA、架构与运行版本；builder 仅消费已验证路径。
- 覆盖旧版已装、目标已装、配方更新但安装未更新及摘要/架构错误。
- 媒体先于昂贵运行库；app 归档与搬移启动先于模型/Studio，可选失败不吞掉诊断或无关验收。
- 本次计算/存储/$0 预算复核；精确 workflow/source SHA、单 job ≤60 分钟、一次 dispatch，普通私有分支追加、旧 CI 状态恢复。
- app/搬移启动/模型/Studio 独立记录，HANDOFF 登记新远端对象；C 保留排除边界。

## Current state
基线首次 run36875057224 源码596bc062，媒体9.0.1_1/0.41.0_9，构建前失败；后续 f6ff6863 仅本地公式检查仍不足。当前完整原件保留，上一 C SHA009d96a0…192ff不是完整私有构建输入。

本轮收尾为真实失败与修订交接，不是.app完成：run36882470527精确d41b3359/workflow/source，在runner core已有rustup/openssl@1.1改动时被过严干净假设停止。真实.app不存在。之后目录隔离修订普通追加e132fda9，仅本机55通过1跳过，24定向通过，未再native运行。有限C已生成af4fc2c2…dd8367b；完整品牌/样本私有保留，不纳入C。

## Tasks
- [x] 首次证据与官方固定输入。
- [x] 安装、身份、builder路径、定向测试。
- [x] 工作流顺序、独立验收和诊断优先留存。
- [x] 免费额度复核、冻结/追加推送/唯一一次新运行（实际failure，不是成功app）。
- [x] 真实结果保全、文档/HANDOFF/C按范围更新。

## Verification strategy
本机定向合同和模拟安装测试；Mac 原生实际安装/运行/打包/解压/启动。Windows结果不能代替Mac。归档SHA与执行文件SHA分别绑定，真实失败保留。

## Decisions
使用专用私有分支的 --ref 修订工作流，尽量不改 main。原工作区HEAD/index不变，私有快照以596bc062为父追加，不推送完整内部历史。

## Findings
首次日志明确 Pouring ffmpeg9.0.1_1、mpv0.41.0_9，PATH工具为/opt/homebrew/bin，arm64。旧流程只是 brew install，未消费锁。未保存安装前API缓存、环境或receipt，不能确证缓存是根因。

## Progress
2026-10-01 开始本轮；用户明确授权新的一次构建与必要普通追加推送，尚无新远端修改。

本地里程碑：官方core0211e9c2同时包含原FFmpeg9.0.2_0/mpv0.41.0_10；两个官方bottle已下载、摘要完全匹配。锁仅增加core/配方SHA绑定；本地22项通过，真实native安装尚待本轮一次运行。媒体先于pip，app先于模型/硬件；回执优先分开留存、启动捕获失败最终使CI失败。最新认证账单：20.7/2000min、0/0.5GB（显示精度限制），$0 Actions预算StopYes。一次60min最多600计费min；拟2GiB实际文件上限/1day约0.072GB月均，额外保守预留后仍低于0.5GB，实际上传以诊断+应用大小判定，未改变预算。

## Blockers
本轮新的一次授权已实际使用，不自动重跑。Mac真实app/搬移启动/模型/Studio目标尚未实现；后修订具体候选e132fda9可审阅，下一次需用户新的单次授权与新额度观察。本轮completed只表示有边界的一次执行与交接收尾，不把未原生验证的安装修订标成完成产品。

## Final verification and objects
新运行36882470527/attempt1/job110437431360，诊断artifact11171454141/11056bytes/SHA398b709c…76cd8、4载荷9135bytes与API/逐件SHA一致。媒体尚未下载/倒入，安装身份不能报告通过。原锁两官方bottle可取得，本轮仅增加core/公式身份；同镜像原core a7496e08与NO_AUTO_UPDATE=1的证据解释旧可选身份，首次API缓存与实际解析路径仍缺。专用分支596bc→d41b3359（14文件）→e132fda9（6文件）为普通追加，无main修改；两次暂停均恢复旧push CI329072173 active，release workflow未改。只有一次新Macdispatch，所有attempt1。未改变可见性/预算、未发布/删对象/下载模型/调用AI，Windows/Docker/VM保持。

新有限C2473载荷/2476成员，139入口链接、CRC/全部成员SHA、2473原Git blob对照通过；10变化3新增0移除、旧C009d96a0保持。审阅931c21e0与private e132源身份分开，CI实际只d41。私有bundle三快照历史已验证，未对外提供。唯一回执/HANDOFF在releases/0.5.0-macos-media-20261001-r2。初次本机测试误继承API凭据并在失败输出出现；失败XML脱敏、后续子进程移除凭据，零AI请求，未写入源码/CI。Qt slot警告保留。
