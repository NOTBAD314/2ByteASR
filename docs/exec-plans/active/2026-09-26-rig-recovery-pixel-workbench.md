# RIG 真实恢复、候选工作台与 Noita 像素进退场

## Goal
先取得 RIG 原请求/响应/校验/恢复证据，再修复真实任务闭环与状态展示，重排候选窗口；保留认可 Noita 静态外观，提供三种主体像素入退场。

## Non-goals
不重做字体、配色、框形、排版，不改识别/工程/设置契约，不覆盖用户产物或其他未提交工作，不另建播放器/代理系统。附件为背景资料，当前用户请求优先。

## Acceptance criteria
- 实际 RIG 请求与恢复尝试可追溯；未知信息明确未知，不从 Noita 推断根因。
- 本地活动、传输、作品正文、校验/渲染独立计量。无正文/保活不冒充远端生成。
- 补全/修复/预览重建依据产物；每次点击立即接受或解释拒绝，单次任务有身份且有界，取消/迟到/重复安全。
- 紧凑候选列表、唯一主预览、分区详情、固定底部主动作；完成后同候选可采用。
- 官方商业效果机制和开源 shader 研究有来源；三种不同主体像素机制，阅读态保持认可外观。
- 共用时钟、可编辑源、PNG 代理和导出；真实渲染/长短句/恢复采用保存重开验证。fixture 与真实供应商分列。

## Current state
本地实施及真实窗口/导出闭环已完成，源码候选可运行。用户已明确授权并完成一次真实 grok-4.7 请求尝试：CLI取得模型清单时TLS握手EOF，随后报告回落4.6，应用终止请求；正文0、重试/修复/重做0、费用未知，真实供应商验收未通过。计划保留 active；额外启动器退出超时仍待查。已有大量脏工作，按本轮基线保护；未改用户原记录或日常 EXE。

## Tasks
- [x] 真实取证、运行身份、基线与回归复现
- [x] 状态/动作/恢复关联与有界清理
- [x] 候选工作台与实际窗口验证
- [x] 参考研究与三种像素能力/契约/代理
- [x] 本地真实渲染、采用/保存重开/导出、源码候选与交付文档
- [x] 获得具体外发授权后，执行最多一次真实 Grok 请求并单独记录结果（失败：TLS/模型清单错误，无正文）
- [ ] 真实供应商成功验收：本次尝试未通过，不能用本地fixture替代

## Verification strategy
所有新验收隔离在 tmp/rig-pixel-20260926，Qt 测试逐文件 offscreen；实际 headed 窗口与渲染另列，不修改系统显示设置。先本地复现，再最少供应商请求；保留原始证据与每轮失败。无凭据/授权则明确阻塞，不拿 fixture 替代。

## Findings
- 截图实际来自 `dist/2ByteASR Noita字幕源码候选 20260926/candidate-studio.py` 的隔离源码入口，提示“死亡空间风格”，供应商 `grok_oauth/grok-4.7`。旧 RIG 实现响应完整，原文 SHA256 `b0e225f0450995b608085e6dae2a0fb5d3928bdeba3bb0f8e542d67b93536031`。
- 实现派发47ms，首服务事件3.156s，首正文909.718s，响应结束973.578s，解析974.687s；远端队列/思考时间未知。不能从本地心跳推断远端生成。
- 5 处轨级 transformOrigin 本应位于 from/to；旧 collect_issues 吞掉 MotionSpec 错误，变成不可安全定位的 candidates[0]。两次恢复任务确实建立，但都本地立即拒绝，没有供应商请求。
- 仅将相同 origin 移入 from/to 的本地可证明修复通过严格校验，零模型调用。实际双行渲染另发现青色字面副本自行换行溢出；统一同文本同字体装饰副本与正文的排版测量后，真实 RIG 完整渲染通过。
- WipePixelate/DissolveTiles/Shatter 官方资料与 GL Transitions MIT 源码已读取。新像素效果操作浏览器 SourceGraphic 的真实字面/框面 alpha，不复制正文，不引入第二时钟。

## Decisions
保留现有 source artifact、ledger、MotionSpec、统一 seek 和 PNG 代理；只扩展所需字段/能力。不会依据附件提示词自动外发或改用其他模型。

## Blockers
历史：一次真实 Grok 账号验收调用在执行前被自动审批拒绝：尚未明确批准具体外发内容/供应商；可能消耗账号额度。没有调用成功，也没有改用其他通路绕过。现已本地截获完整9449字符正文、0图片附件，交付包的“待授权供应商测试.md/待授权请求正文.txt”可审阅。目标 grok_oauth/grok-4.7，generation=1/repair=0/redo=0；请求内容若不同于本地截获则停止。用户随后明确授权“授权使用grok帐号发送”，审批阻塞已解除。首次正文一致性检查发现临时新增的公开参考段落，零模型调用即停止；复用已批准参考后组装正文逐字相同，派发一次。当前阻塞为实际TLS/模型清单失败；单次尝试预算已使用，不自动再发或改模型。

agy 读图在沙箱内遇到本地日志权限与网络拒绝，未取得意见；已停止该次进程，改为直接查看本地真实图像及完整动画。没有声称 agy 审核通过。

现有工程进入本轮前已有百余处未提交修改及未跟踪模块，本轮基线保存于 `tmp/rig-pixel-20260926/baseline`；不整体提交无关识别/术语/打包工作。

提交只暂存从本轮基线可独立应用到原索引的差异与本轮新增文件；与既存工作重叠、不能干净拆分的文件保留原工作区，完整差异和哈希保存于 `tmp/rig-pixel-20260926/turn-checkpoint`。检查点提交不是可单独构建的完整当前工程，验证结果对应当前工作区；没有将此前未提交的字幕/识别工作冒充本轮新改动。

## Verification evidence

|证据类别|结果与位置|
|---|---|
|真实历史供应商 RIG|原任务 `tmp/noita-20260926/user-candidate/local/2ByteASR/SubtitleStudioPreview/logs/theme-drafts/d016c1a55f704497ae4a74e62d31bfda`；`creative/candidates/A/v1` 保留 provider-prompt、provider-original、provider-assembled、timing 与 ledger；`candidate-retries/c599ede57ed741dfaff0f1bd9b15df26`、`5b0783a68050421b90f47ebff9aadc91` 是实际点击后的两次本地失败记录。不是新供应商测试。|
|精确错误与本地修复|track 0/3/5/24/28 的轨级 transformOrigin；完整 validator 路径和原错误保留在隔离 `rig-local-repair`；本地0次模型归位后严格验证、RIG真实动画及双行文本通过。原 raw SHA 如上，assembled SHA `07aa98322b3140fc38837d5c49ae554dfbf945dd6554ecbea3b7e8faf2d7061e`。|
|定向回归|`scripts/run_isolated_tests.py`：test_pixel_recovery、test_candidate_workbench、test_authored_generation、test_authored_repair、test_provider_response_framing、test_cli_text_transport、test_motion_wiggle、test_workflow_design_recovery，共103 passed。涵盖乱序/取消、显式恢复不永久锁、未知进度、无效源码立即拒绝、可变GIF帧时长。|
|三组本地渲染|`tmp/rig-pixel-20260926/full-pixel-final/result.json` passed，kind=local_fixture、provider_calls=0；3×6s/1.5s完整片段，1280/1920验证，长短/中英数字标点，50/100/300ms短cue；正反seek逐像素相同，v8读态相同，HTML往返，1.5s代理45帧与5个源采样相同，最后编码帧透明。|
|普通窗口真实 RIG|`rig-ui-r2/result.json` passed，source_settings_unchanged；生成阶段46项、第二进程重开13项。恢复按钮真正建立任务→局部修复→原候选更新→可采用→保存重开→6s/720p/30fps/180帧压制；预算calls为空。|
|普通窗口 Noita|`noita-ui-r1/result.json` passed，source_settings_unchanged；导入/修改中文英数/undo/redo/恢复/代理/保存28项、重开15项；6s/720p/30fps/180帧压制。这是本地源测试，不是供应商新作品。|
|最终工作台 headed|`workbench-final/result.json` passed；Windows隔离桌面175%缩放、1120×760/900×640/720×540逻辑尺寸，底部按钮可见、文案不裁、主预览完整、选择/更新/关闭重开保持。最后列表紧凑化与GIF时长修正后再跑通过，截图已直接检查。|
|完整视频解码|`decode-validation.json`：14段，包括RIG/Noita生产导出及三组主/上下文长短片，ffmpeg全程解码0错误。|
|性能口径|Noita代理worker更新中位31ms，初次p95 47/max78ms，重开p95 63/max188ms；代理帧工作中位5.73/5.20ms。并非显示器呈现帧率，不声称物理屏幕零掉帧。|
|交付|`dist/2ByteASR-RIG-Pixel-20260926/index.html`；4组可编辑HTML/JSON、4cue示例工程、独立源码Studio启动器、只播动画，不自动调用AI。项目加载与源档案往返已验证；`launcher-smoke/result.json` 的 startup_passed=true：交付启动器实际打开1个Studio窗口、4cue/4recipe；附加自动退出在75秒内未结束（shutdown_passed=false），测试树已回收，原因未确定，不宣称该启动器退出通过；未重新冻结EXE。|
|真实供应商尝试|`real-grok-v9-authorized/acceptance-receipt.json`：kind=actual_provider_attempt，1次CLI派发、0次retry/repair/redo、约6.985s结束；model-list TLS handshake EOF→fallback警告→应用终态unsupported_capability，stdout0字、usage/cost null，清理完成。`provider-approval`仍是原始未发送预审记录，`real-grok-v9`是正文变化保护拦截（dispatches=0），三者不混同。|

扩展回归有3项既有失败：`test_short_theme_loads_distinct_packaged_reference_and_hashes`（已有共享参考哈希）、`test_failed_provider_raw_saved_and_never_local_fallback`（已有Balatro组件schema）、`test_direction_failure_and_overall_budget_never_start_source_requests[292]`（已有自动补全策略）。`check_preexisting.py` 使用本轮修改前 caption_creative_pipeline/authored_generation 再跑，`preexisting-tests.log` 同3项失败，不冒称全套测试通过或顺手改变这些范围。

验证过程中两次局部尝试失败均保留：pixel r1缺轨结束映射、r2阅读态原裁剪边界丢失，分别修复后 final通过；RIG UI r1审计复制器重写已哈希的assembled JSON，改为只迁移ledger路径后r2通过，原用户证据未动。

## Progress
- 2026-09-26 开始：读取规则、附件与当前链路，定位真实 RIG 目录。
- 2026-09-26 取证里程碑：实际原始响应、两次恢复和源码入口确认；新证据在 tmp/rig-pixel-20260926。原 RIG 全程预览通过，三种像素关键帧已生成；这不是新的供应商调用或美术认可。
- 2026-09-26 本地闭环里程碑：103项回归、RIG59/Noita43项实际UI、14段全解码、三组静态一致/时钟/代理验证通过，交付源码候选。ADR0068与架构/项目状态已同步；实际Grok新请求待具体授权，未宣称整轮完成。

- 2026-09-26 检查点：`eba786f`、`21651d2`仅收录可分离差异与新增文件；其余本轮与既存工作的重叠文件仍完整保留工作区，`dist/2ByteASR-RIG-Pixel-20260926/本轮源码检查点.zip`附当前源/基线/独立补丁。附加启动器检查打开4组示例成功，但自动退出超时，已停止重复尝试并明确记为未通过；原RIG与Noita普通两进程审计通过不被用来覆盖此项。

- 2026-09-26 授权后真实尝试：派发1次/无正文/无重试，保留原请求、schema、CLI流、timing、预算与失败回执。交付页新增“真实Grok测试.md/json”，不把费用未知写成免费，不把清单TLS失败写成4.7下架。没有新增模型成功候选，也没有改用4.6。
