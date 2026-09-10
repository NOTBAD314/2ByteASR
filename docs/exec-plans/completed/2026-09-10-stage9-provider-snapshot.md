# Stage 9 ProviderSnapshot、路由、诊断与缓存一致性

## Goal
在一次ASR任务中冻结当前active profile，使Stage8/9、预检、重试与缓存使用同一不可变ProviderSnapshot；HTTP不得回退CLI。用户限时60–75分钟，2026-09-10 14:43 CST开始。

## Non-goals
不改主题、字幕重叠、时间轴、吸附、播放、音频、依赖环境；不重做数字boundaries协议；不完整ASR、不运行CLI/浏览器、不长测。仅源码门通过后允许一次独立测试包，旧EXE保留。

## Acceptance criteria
- [x] active DeepSeek覆盖旧flat CLI；Stage8/9/preflight同snapshot指纹，明确CLI选择才允许CLI（生产入口离线测试）。
- [x] 每批attempt有脱敏身份、cache/version、输入规模、队列/传输时点、响应/validator/fallback及准确错误枚举；未知观测写null。
- [x] queue不消耗request预算；connect/read_idle/total独立，total≤300秒。
- [x] grouped完整身份版本化；legacy miss不删除；仅文字/边界验证成功AI结果写缓存；成功partial可恢复。
- [x] 先写定向测试；8类用户指定门及两项既有fallback失败重新核对，不修改旧断言。
- [x] polished只读→最长102字batch生产入口，成功才至多7批Stage9-only；每场90秒取消；第二次已验证缓存0请求。
- [x] 限定文件提交、文档/ADR、验收和单次独立构建记录；停止等待真人验证。

## Current state
入口HEAD97a6b0f；只有既有未跟踪dist-prev-8f242df-prebuild/，不处理。审计已证明grouping旧import设置与动态core分裂。旧grouped有provider/model/base_url但缺protocol/transport和发送身份绑定。

## Tasks
1. 测试先行：快照路由、缓存隔离/partial恢复、诊断分类、队列预算、文字守恒。
2. 窄ASR快照契约接入RuntimeContext，现有ProviderService/adapter支持冻结端点。
3. Stage9逐attempt诊断、独立预算与缓存验证；Stage8只接同snapshot和实际身份文案。
4. 定向回归、真实bounded Stage9-only、可选一次独立构建及指纹核对。
5. 文档、提交和结果交付。

## Verification strategy
离线fake sender和短loopback HTTP故障；不调用真实CLI。真实诊断原polished缓存只读，复制数据到tmp/stage9-provider-snapshot，隔离日志/缓存/配置。场景最多90秒，driver设取消令牌；真实attempt有限，不进行自动无限重试。

## Decisions
- 快照为内存对象，不改变用户schema；完整端点和凭据仅私有字段，日志使用无query身份及hash。
- 复用现有ProviderService；只对快照请求启用queue/request独立预算，避免改变Studio主题等其他调用者。
- 保留现有数字boundaries与语义修复；单独维护prompt/schema版本，不重写断句算法。

## Findings
endpoint_from_settings对非统一group可读flat配置，因此快照解析必须显式从active profile绑定两阶段，不能只把旧settings做deepcopy。

## Progress
- 14:43 开始，状态与审计、现有调用边界已核对。
- 第一里程碑：42项定向测试通过（5.21s，tmp/stage9-provider-snapshot/targeted-r4.log）。包含真实Stage8/9+预检同指纹、无隐式HTTP就绪请求、partial缓存恢复、原文标点/空格恢复、loopback 429/503/read/total/cancel与解析失败；真实Provider请求仍0。
- 红测已先行；修复了新测试暴露的边界集合JSON序列化、broker额外就绪请求、标点/空格规范化破坏逐字符守恒。初次numpy DLL权限、缺tmp父目录及新代码缩进失败单独保留，不掩为生产根因。
- 接下来只做相关兼容回归、既有两项fallback复核和有界Stage9-only；源码定向门通过后才考虑一次独立构建。
- 真实结果：最长原batch3/S02/102字，1次HTTP请求、2.109s、1miss/0hit/0fallback；随后唯一一次7批（52/52/102/71/86/78/4字）并发1，7次HTTP 200、13.140s、7miss/0hit/0fallback。两场均原文逐字符一致。
- 网络禁止的相同输入复跑：0.437s、7hit/0miss/0fallback、Provider请求0。原应用settings及polished字节前后相同。受控Stage9场景真实请求总计8，没有Stage1–8运行。
- 配置来源边界：源码目录现为Gemini，首次inspect已停止、请求0；实际用户EXE配置来自LOCALAPPDATA（当前DeepSeek V4 Pro），随后显式只读该配置，未改动两份配置。snapshot=09c3ba444c7d9f33ae30f8250e5b7f2990cb615bd2cd8bbc167c065d60175303。
- 最终9文件99项定向回归通过（19.36s）；活动时钟改用perf_counter后10项诊断复测通过；源码无GUI自检通过Stage8/9同身份、原文、cache0请求。首次旧兼容fixture仍mock旧resolver，且未隔离新RuntimeContext，不能作为已证明纯离线证据；已改为每例隔离任务+凭据reader+禁止网络，并保留原业务断言，复跑15/15。
- accuracy_consensus：4通过/2原有失败（0.79s），仍为13/16字本地comfort切分；不是路由故障，未改其断言或本地算法。其中“单肩包”拆词质量问题留待后续。
- 下一步：提交第二里程碑，执行获准的唯一一次独立构建及包内离线自检/Build Truth；不再发送模型请求。

## Blockers
无。历史CLI具体厂商/PID/TTFT仍缺证，不影响修复当前配置所有权。


## 最终交付（源码与冻结自动验收完成，真人待验）

| 项目 | 结果 |
|---|---|
| 入口提交 | 97a6b0f（审计文档） |
| 实现提交 | e2ce52c：不可变快照/路由/诊断/缓存；20c1b9e：真实复用验证及冻结自检，最终运行源码 |
| 定向测试 | 9文件99通过，19.36s；Windows活动计时统一后10项诊断复测通过，4.22s |
| 旧fallback债 | accuracy_consensus 4通过/2失败；13/16字comfort规则及“单肩包”拆词，未改旧断言或本地分段算法 |
| 102字真实批 | 2.109s，1请求，1miss，0fallback，原文逐字符一致 |
| 唯一7批真实场景 | 13.140s，并发1，7次HTTP 200，7miss，0fallback，原文逐字符一致 |
| 相同输入第二次 | 0.437s，7/7cache hit，0miss，0fallback，HTTP发送被禁止，Provider请求0 |
| resolved snapshot | deepseek / deepseek-v4-pro / openai_compatible / openai_compatible_chat / https://api.deepseek.com/v1 |
| Snapshot fingerprint | 09c3ba444c7d9f33ae30f8250e5b7f2990cb615bd2cd8bbc167c065d60175303 |
| Profile revision | 80ec782ae7f252e22a596fb0864474d7d0e937862316c096ac650a14d6f5ce36 |
| 预算 | queue120 / connect10 / read_idle120 / total120秒独立，真实诊断场景另有90秒取消 |
| 构建次数/时长 | 仅1次，PyInstaller约206.4s；独立dist/work，不覆盖原EXE |
| 独立EXE | dist/stage9-provider-snapshot-20260910/2ByteASR/2ByteASR.exe |
| EXE字节 | 12,127,222 |
| EXE SHA256 | e7b3e5bf95fb384ce9518a7d720fefc7664f1d100460ba5f57db1b8ac2ca9026 |
| SourceSHA256 | 32b064e69efea27efeff0bbe21e3699f074bd03ee9d815109040343b36054722 |
| Build Truth | 499输入，487原文件，255归档模块，错误0；raw/compiled有重叠，不相加当输入总数 |
| 包内自检 | frozen=true，Stage8/9同HTTP快照，原文一致，cache复用0请求，真实HTTP/CLI均0，正常exit0 |
| 用户数据 | 用户应用settings与polished前后字节一致；旧grouped/partial和既有dist-prev备份保留 |
| Build dirty | true，仅因接手时已有未跟踪dist-prev备份；构建前tracked diff为0，所有生产修改已提交 |

证据统一在 `tmp/stage9-provider-snapshot/`：[交付JSON](../../../tmp/stage9-provider-snapshot/delivery.json)、[真实7批逐attempt](../../../tmp/stage9-provider-snapshot/live-installed/all-result.json)、[零请求缓存复跑](../../../tmp/stage9-provider-snapshot/live-installed/cache-only-result.json)、[包内自检](../../../tmp/stage9-provider-snapshot/frozen-selftest/result.json)、[Build Truth](../../../tmp/stage9-provider-snapshot/build-truth.json)。99测试与旧失败原日志均保留。路径链接在移动到completed后仍相对于同一层级。

### 修改文件

- `docs/PROJECT_STATE.md`
- `docs/VERIFICATION.md`
- `docs/adr/0021-asr-provider-snapshot.md`
- `docs/adr/README.md`
- `docs/architecture/packaging.md`
- `docs/architecture/recognition.md`
- `docs/exec-plans/active/2026-09-10-stage9-provider-snapshot.md`
- `moss_firered_pipeline.py`
- `quick_start.py`
- `scripts/verify_stage9_snapshot.py`
- `subtitle_core.py`
- `tests/test_cloud_preflight_and_fusion_speed.py`
- `tests/test_stage9_cache_and_budget.py`
- `tests/test_stage9_http_diagnostics.py`
- `tests/test_stage9_production_path.py`
- `tests/test_stage9_provider_snapshot.py`
- `twobyteasr/ai_providers.py`
- `twobyteasr/asr_http_transport.py`
- `twobyteasr/asr_provider_snapshot.py`
- `twobyteasr/cache.py`
- `twobyteasr/grouping.py`
- `twobyteasr/llm_adapter.py`
- `twobyteasr/llm_config.py`
- `twobyteasr/polishing.py`
- `twobyteasr/provider_service.py`
- `twobyteasr/runtime.py`
- `twobyteasr/segmentation.py`
- `twobyteasr/service.py`
- `twobyteasr/stage9_acceptance_audit.py`

### 尚未证实的限制与证据缺口

- 未进行新的Stage1–8完整识别、未播放音频或长测；真实API只验证Stage9及现有polished输入。包内为禁止网络/CLI的生产路径夹具，不冒称冻结完整ASR或用户验收。
- 真实并发仅1；未追加并发2云端场景。模型语义/字幕美学和时间轴重叠不属于本轮验收。
- 请求日志的connect_ms、模型ttft_ms、缺失HTTP request id均为null；first_activity/last_activity为HTTP响应体活动，不是模型首token。原始实测Windows低分辨率monotonic计时可出现约1ms相对误差，最终代码活动耗时已统一perf_counter并经回环复测。
- HTTP调用方总时限与取消有界；DNS/未收到response的底层连接收尾可能晚于调用方返回，记录transport_cleanup_pending，不伪称所有网络层瞬间终止。已有response时只关闭本请求socket。
- 历史CLI具体厂商、模型、PID、TTFT和queue wait仍缺证。本轮只用假进程测试CLI退出分类，未启动真实CLI。
- 首次运行旧兼容测试，缺密钥fixture只mock旧resolver，且未隔离新任务context。无法证明该首次运行完全无HTTP发送（可能涉及“测试字幕”4字合成校对输入），也未留下可确认其状态的请求记录；不把它称作纯离线通过或将本轮所有HTTP总数冒称精确8次。随后已隔离任务与凭据reader、显式封网，并保持原断言复跑通过。**8次指有完整记录的受控Stage9场景**。
- 原有两个fallback质量失败没有被改断言掩盖。本轮不修“单肩包”拆词；应独立处理本地分段语义。

### 验收结论

本轮限定目标的源码与独立包自动验证已完成；单一Snapshot已由Stage8/9/预检生产路径及包内重放证明。所有受控Stage9真实请求为HTTP，没有静默CLI回退；7批有完整成功证据，第二次零请求缓存复用。完整onedir目录须保留，不能只拷EXE。

停止继续实现，等待用户真人验证。下面四项仅列为后续任务，本轮没有实施：

1. 区分真实声学叠说与 `+200ms` 显示补偿制造的接话重叠。
2. 扩大字幕两端 resize hit target，使用水平双箭头光标和边柄高亮。
3. 为吸附增加目标线、目标类型、时间标签与吸住/脱离 hysteresis。
4. 实施 AI 字幕设计 V3。
