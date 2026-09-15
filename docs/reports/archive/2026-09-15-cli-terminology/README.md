# 词库/校对长输入修复与剩余验收

## 1. 实际版本与错误来源

失败任务 `c9e07c7c46644307939735d276c8f3fa` 来自当时默认冻结包 **99df3e1**，SourceSHA `6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e`（536输入）；根启动器优先 `dist/2ByteASR/2ByteASR.exe`。接手时没有运行中的应用。失败日志选择 `grok_account / grok-4.6`，现有 Grok CLI 1.0.5（5115b46bc9）。用户后来选用的 DeepSeek 配置没有改动，本轮隔离验收显式复用失败任务的 Grok 账号。

旧包的33636和30509字符被通用30000守卫拒绝；其他批次正文进入argv。现有CLI+纯合成25800字符/转义34435 UTF16参数在 `subprocess.Popen/CreateProcessW` 原生复现WinError206，模型进程尚未启动，与视频标题无关。入场源码已有部分文件传输，词库/校对也已接broker，但实际检索未启用、共享adapter含可变请求状态、超预算进入通用重试、完整请求装箱和局部缓存仍有缺口。

## 2. 最终调用边界

```mermaid
flowchart TD
  UI[正常识别UI / 任务重试] --> ASR[worker / Stage 8、9]
  ASR --> Terms[domain_terms：候选去重、证据、全局冲突]
  ASR --> Polish[polishing：完整cue装箱、coverage回执]
  ASR --> Group[grouping：完整segment装箱、边界验证]
  Terms & Polish & Group --> Broker[provider_for_stage / 请求独立adapter]
  Design[主题生成 / 精修 / 数值patch] --> Adapter[CLIProvider共享传输]
  Broker --> Adapter
  Adapter --> Budget[provider_input_budget：序列化输入、输出预留、实际启动链]
  Budget --> Grok[Grok官方prompt-file]
  Budget --> Agy[agy官方NDJSON stdin + schema文件]
  Budget --> Codex[Codex stdin]
  Grok & Agy & Codex --> Owner[请求Job Object / 取消 / 等待子树退出 / 清理]
```

各请求独立记录业务/父子ID、模型/CLI版本、字符/UTF8/序列化字节/转义UTF16、token估算与输出预留、传输和失败阶段。token估算仅作预算，不能计费。正文不经shell展开；Grok总用短目录文件，agy用其自己的stdin协议，四个请求不共享文件/session/adapter。外批最多4，Grok broker受控2路，子拆分串行，共用取消及重试池。

按最终系统提示、schema、词库和目标正文装箱，不截断cue/JSON。校对要求同序完整 `checked_ids`；异常单cue明确降级。固定长度/Win206/认证/权限/取消不原样网络重试；网络/限流有限退避。成功子批次独立缓存，失败回退不写成功缓存；缓存含正文、词库/映射、Provider/模型、协议和配置。取消与迟到结果拒绝写入。完成页显示成功/回退数量、分类及重试入口；三种术语状态独立。

## 3. 同一Grok的真实验收

全部发送内容是合成夹具，未上传原视频或私人字幕。正常UI注入合成上游ASR证据，后续使用真实生产服务：13个已核验原神词、80候选、96条双speaker字幕、6个外批。12个真实校对子请求覆盖1…96全部ID；随后修复术语重复上下文预算，6次真实联网批次覆盖全部候选，取得12份搜索结果，已成功校对6批缓存复用，新增校对请求0。术语/校对实际argv最大分别1021/1004 UTF16，18次请求均确认所属子树退出并完成清理。失败原件保留。

Grok确实执行 `web_search`，保存completed工具结果和来源URL。此次没有达到原有证据门槛的新网络映射；可靠修正“阿雷奇诺→阿蕾奇诺”来自既有核验词，“洛琪娜”证据不足保留。最终提交cfa30d4 / SourceSHA `f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a` 上，正常UI缓存重放17.0秒、保存及新进程重开核对正文、ID、speaker、时序、状态均通过，用户设置不变。亲看完成页实图，6批/96条成功、0回退；新增模型调用0，缓存验证不等同重新调用模型。

独立33636字符长输入探针8.156秒返回首/中/尾三个标记，原argv34456→实际962 UTF16，文件84639字节；文件仍受模型预算控制。29999/30000/30001/30509/33636、特殊字符、四并发、取消/孙进程退出、单条超长、coverage、局部缓存及既有设计修复均有自动测试。agy/Codex是本轮协议回归，百炼是官方协议夹具，均不冒充新增真实模型验收。

费用按两条业务线分开：**P0共21次**（12校对+6术语+3探针），已知 **$0.56424048，另1次未知**；**正常AI三稿另1次，费用未知**。合计22次，已知金额不变，未知2次。每请求记录见 [P0账本](../../../../tmp/cli-terminology-20260915/p0-real-ledger.json) 和 [总账本](../../../../tmp/cli-terminology-20260915/all-real-call-ledger.json)。

## 4. 旧问题的实际状态

| 项目 | 本轮证据与结论 |
|---|---|
| native双说话人播放重影 | 已关闭已复现的非重叠场景：后台对富化snapshot误判remotion，与native ASS重复画字。改按作者recipe路由后，同一24fps夹具589 WGC帧，原17边界/60连续失败降至0，seek/scrub通过。 |
| 高级50ms首帧 | HTML20条短夹具零失败；静态在媒体2.500秒应显示cue-12/A却仍是B，1个旧字帧。没有空白不等于首帧正确，仍未关闭。 |
| 100ms重叠 | 三路各6个重叠帧不满足完整可读cue集合。native两cue作者位置相同导致遮挡；静态/HTML仍单cue所有权。没有删speaker、取消重叠或改作者位置过门。 |
| 正常AI三稿 | 真实Grok一次：spawn28.8ms、首stderr1.407s、首stdout4.901s、最后stdout150.721s，正文0；约300.25秒总预算超时，退出码1、所属子树清理完成。未执行解析/预览/选择/应用/保存重开；思考不算成稿。名称修复已改为消耗父任务剩余预算，未加超时。 |
| 通用视频帧PTS | 无条码7.91MB源完整解码1800帧，用无遮挡ROI唯一像素匹配真实有理PTS；正常UI播放139样本中131匹配、8不确定。重复/不确定画面不填PTS；有VFR时间戳单测，尚非任意裁切/HDR/VFR视频的全面实机验收，也不声称物理扫描时间。 |

严格播放保持224cue/双speaker/动画/面板，112边界全部采样：

| 门 | 实测ms | 要求ms | 结果 |
|---|---:|---:|---|
| 边界P99 | 38.3562 | ≤20 | 失败 |
| 移动最大间隔 | 45.1652 | ≤33.4 | 失败 |
| heartbeat最大 | 33.2225 | ≤50 | 通过 |
| 边界P95−普通P95 | 12.2072 | ≤4 | 失败 |

最坏窗口主要在边界 `apply_playhead` 17.365ms及随后事件延迟，cursor自身绘制约0.15ms；light证据不足以进一步认定具体子调用。原失败视频、gzip事件和窗口均保留于 `tmp/cli-terminology-20260915/{advanced50ms,overlap100ms,strict-light,normal-ai-r1}`。这些是未完成的工程/模型验收项，不是已修复声明。

## 5. 旧HTML基线

仅检索历史记录明确指向的 `tmp/preset-export-20260911`、`tmp/cli-playhead-html-20260911` 及两份删除清单。确认95,582,880字节旧片在上轮清单中删除，SHA `5d72570184234cf4716907ae0189d28d309f1354c337a464e3a98ba6a2f053c1`；已知目录没有同SHA副本，**基线缺失，无法复验**。未做全盘搜索、未用新HTML代替。见 [检索证据](../../../../tmp/cli-terminology-20260915/old-html-baseline-search.json)。

## 6. 回归与启动

首轮完整314文件结束为2745 passed / 6 failed / 0 JUnit errors / 0 skipped，另1文件Qt进程AV；期间另一桌面入口任务修改源码/测试，版本指纹门失败。该轮及失败原件保留，不拼入最终全绿数字。修正旧协议/Qt生命周期/样式通知测试夹具后，六失败文件完整复核70通过；Ctrl+A生产逻辑与100ms阈值未改。

最终在提交 **cfa30d478ce84c8d1a6d4b9bcd83014ee25e9be6** 上一次完整运行314文件：**2753 passed / 0 failed / 0 errors / 0 skipped**，全部文件进程退出码0，总执行器退出码0。编译、入口编译、发布卫生及运行前后源码/测试指纹四项均通过。SourceSHA **f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a**（597输入），全部测试及辅助文件SHA `664aa3d025595c1097fbe08a51d93ab30f2ff7beda3b46deaa458f0b2e7fc345`，开始与结束完全相同。收尾提交只改文档，不改变受测源码和测试。见 [同版本完整回归](../../../../tmp/cli-terminology-20260915/full-regression-stable/result.json)。

本轮未构建包，构建门未满足。直接运行新实现：

```powershell
Set-Location -LiteralPath 'C:\Users\12\Desktop\2ByteASR'
.\.venv-main\Scripts\python.exe quick_start.py
git rev-parse HEAD
.\.venv-main\Scripts\python.exe -c "from pathlib import Path; from twobyteasr.build_identity import source_snapshot_sha256; print(source_snapshot_sha256(Path.cwd()))"
```

原99df3e1旧包不含本轮共享预算/完整文件传输、真实搜索、分批coverage/局部缓存、完成汇总和native路由修复。**另一桌面接入任务已更新根启动器和默认EXE**：当前包记录8cd1730777f7272fba3f0c221576ba79675dadbf / SourceSHA `10e750e46b296a0f9546a30972d04d66cb06664ffb6d727430b26f0eb37bb110`（597输入，构建2026-09-15T13:15:41Z），EXE SHA `a5ea8c7d9832cee44f2960399b079cbabbb54f4e5e6bba9ac8e4e7d7805e8d09`。本轮只读Build Truth核对309编译模块全部与当前生产源码一致；唯一原文件差异为最终更新的 `scripts/run_test_suite.py`，因此整体SourceSHA不相同。该包包含本轮生产修复，但不是最终源码完全同字节的字幕验收包，未通过的播放/AI门仍有效。见 [默认包逐文件核对](../../../../tmp/cli-terminology-20260915/external-default-build-truth.json)。避免同时开其他实例，正常入口有单实例转交行为。

## 7. 存储与保护

同口径tmp逻辑体积 **42,698,806,998→48,641,523,369 B（42.70→48.64GB）**，普通文件660,844→706,786，重解析点跳过3849→6237，起止扫描错误均0。GetCompressedFileSizeW本轮计量与逻辑字节相同，不直接等同上轮44.02GB的allocation口径。全局增量5,942,716,371字节包含另一任务构建/备份，不能全部归因本轮；本轮目录最终保留2,329,892,266字节验收证据及测试输入。见 [起始](../../../../tmp/cli-terminology-20260915/audit-start.json) / [最终快照](../../../../tmp/cli-terminology-20260915/audit-end-final.json)。

全部测试进程复用 `.venv-main`；环境损坏测试每轮仅main/moss两个可重置槽，离线安装测试另需三个环境。本轮一次专项及两次全量共12个新环境，现已全部清理，261,464文件/6,706,006,766字节；另删除73个隔离Chromium/GPU生成缓存目录和33份与仓库保留原字体SHA完全相同的测试副本，4,146文件/968,046,948字节。累计清理 **265,610文件/7,674,053,714字节（7.67GB）**，全部目标确认删除。清理前核对所有权、绝对路径、进程占用和重解析点，逐项清单见 [环境](../../../../tmp/cli-terminology-20260915/environment-cleanup.json) / [缓存与重复字体](../../../../tmp/cli-terminology-20260915/rebuildable-cleanup.json)。旧37个环境、其他任务备份、用户报告/项目/配置、唯一输入、验收录像、原稿与原始失败日志均保留。用户已有README SHA保持 `1b38f754cc45d1db495a34f1d1fc4dc36bb328d9f57d1bca0aa73c40d5e0e3bf`；启动器/默认EXE相对起始改变来自第6节另一任务，未冒称全部保护文件哈希不变。

生产/验证改动已分块提交d3819cc、e564ff0、0532d07、9cf7c19、df19515、cfa30d4；未push。用户已有README修改不纳入提交。当前状态和后续验收以 [活动计划](../../../exec-plans/active/2026-09-15-cli-terminology-polish.md) 为准，计划保持active。
