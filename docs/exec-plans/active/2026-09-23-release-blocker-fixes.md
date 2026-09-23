# 发布阻断修复（2026-09-23）

## Goal
以当前代码和上一轮审计原始证据为准，实际修复 A02/A01/G02/D01，再修复 D03/G03/G01。

## Non-goals
不改性能架构、界面设计、模型能力、用户数据契约；不覆盖日常 EXE、根启动器或默认 dist；不处理本轮外的审计条目。

## Acceptance criteria
- 每项先取得修复前失败测试，再以最小生产改动转绿；正常、失败、取消、乱序、保存重开按相关路径覆盖。
- A02：canonical 字幕逐字段保留；source 与 timeline_recognition 的 Q/W/气口/撤销重做及导出投影正确。
- A01：请求冻结输入并绑定会话、工程、序列；过期进度/失败/结果无副作用；离开/关闭取消且持有运行线程至 finished。
- G02：候选验证后发布；失败保留旧目标；多格式不能假报全成功。
- D01：真实存储错误区别于重复；部分成功准确，失败候选可重试。
- D03：方案恢复完整非密钥 LLM 身份；旧方案兼容；异步模型回调不能污染后续选择。
- G03：只用现有随包浏览器可完成分段 HTML 导出；缺浏览器明确失败且不下载。
- G01：拒绝外部 CSS/SVG 资源并有渲染请求边界；保留合法本地字体、内部 filter、data 纹理；回环探针零越界请求。
- 源码、自动化、独立冻结候选、真实桌面分别列证据与开放门。

## Current state
起点 c93124a / feature/subtitle-studio；tracked 干净，已有未跟踪 .v2c/、audits/ 保留。日常包 0.2.5/bc9b98a。用户已让忽略未找到的 Release_Blocker_Fix_Prompt.md，按本轮七项要求执行。

## Tasks
- [ ] 第一阶段 A02、A01、G02、D01
- [ ] 第二阶段 D03、G03、G01
- [ ] 相关自动化和真实短媒体/浏览器验证
- [ ] 独立候选构建、身份、冻结验收
- [ ] 真实桌面验收（能力不足保持开放）
- [ ] 更新状态/架构、按里程碑提交

## Verification strategy
所有合成工程、配置、日志位于 tmp/release-blockers-20260923；Qt 逐文件独立进程 offscreen，隔离环境凭据和 QSettings。原审计证据只读。失败日志与 JUnit 保留；不把模拟回调或 offscreen 当桌面验收。不调用真实云端/模型。

## Decisions
主代理统一生产改动；两名子代理仅只读复核 Provider/词库和渲染边界，不修改共享状态。

## Findings
A02 当前仍调用 ripple_cues 改 canonical；projected_cues 已有 source 和 recognition 捕获域协议，可沿用。

## Progress
- 已读四份审计主文档、生命周期原始探针、当前入口/时间域代码；开始失败回归。
- A02：修复前 8 败，修复后 8 过；原非破坏剪辑 8 过、气口 6 过。额外锁定并修复 normalize_timeline 把 2x 重置为 1x、静音区间未按 rate 换算；未新增时间体系。P6 文件 11 过/2 败（默认锁断言、隔离环境个人 skill 不可发现），保持记录，待基线复核。
- A01：原函数实际 mixin + 延迟信号 10 败→10 过；冻结 worker 输入，工程对象/session generation/runtime revision/序列与请求身份共同校验；预览再次应用校验；取消立即失效，parentless QThread 持有到 finished，关闭后台有界等待。
- G02：6 败/1 过→7 过。全格式先 staging/回读再逐文件原子 replace；Windows 锁导致部分发布会抛带精确 published 回执的错误，不声称多文件原子；CRLF/U+2028/U+2029 正常回读。校验/磁盘写失败旧目标逐字节不变。
- 证据：tmp/release-blockers-20260923 下各 before/after/final 日志与独立 JUnit；尚未冻结或真实桌面验收。
- A01 最终 11 项通过，新增真实 QThread 取消→排队成功丢弃→finished 释放验证。第一个 11 项测试草稿误把重复 apply 断言放入新测试，修正测试位置后通过（不计产品失败）。A02/A01/G02 里程碑提交 e26a369。
- D01：真实 atomic_write_json 故障注入 7 败→7 过；既有失败测试 7 过、词库 UI 6 过。存储 I/O/损坏文件不再返回重复，候选部分成功/失败可重试；历史采用原子写并独立报告失败；所有手工 add_learned_mapping 调用方加错误边界保留输入。首次 history 改动 Path 未转 str 被测试发现并修正，保留日志。

## Blockers
尚无实施阻塞。真实桌面/冻结是否可完成按实际环境记录。
