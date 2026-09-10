# ASR Stage 8/9 路由与断句失败审计

审计日期：2026-09-10。入口 HEAD：`4bb4f37d7e8f2c8e6765b4541371303d8b489ad1`。入口 `git status --short` 只有既有未跟踪 `dist-prev-8f242df-prebuild/`。本子审计只写 `tmp/caption-audit-20260910/`，没有修改生产代码、配置、用户缓存，没有构建，没有真实模型请求。

## 结论与证据等级

**已证实：Stage 8 在本次历史运行中使用 DeepSeek HTTP；Stage 9 的失败来自 CLI 进程超时路径。把界面上的 `deepseek-v4-pro` 当作 Stage 9 实际模型，是错误的证据归属。** 当前源码保留了可离线复现的配置分裂：Stage 8 动态读 `subtitle_core.RUNTIME_SETTINGS`，Stage 9 读取 `from subtitle_core import *` 导入时的旧对象；UI 保存设置会整体重绑前者。Stage 9 打印模型名、计算缓存签名，又通过定义于 core 的函数读取新对象。因此同一批次可以“打印/缓存声称 DeepSeek，实际向旧 CLI 发请求”。

**已证实到 transport 类别，未证实到历史 CLI 厂商/模型。** 指定 auto_asr 日志包含 4 个 `AI CLI 请求超时。` 最终错误；该文字在实际 dist 的 `CLIProvider` 进程 deadline 分支抛出。Stage 8 有 4 条 HTTP 200 调用审计，Stage 9 没有 HTTP 调用记录。历史 CLI 的 PID、命令、provider/model、stdout、TTFT 没有保存在指定日志中，不能断言当时具体为 Grok 4.6，也不能把本轮人为设置的 Grok 离线夹具当作历史事实。

**已证实：当前 Stage 9 已要求只返回数字 `boundaries`；并不要求完整回显原文。** 控制台“禁止改字，仅插入 |”是旧文案。最长真实失败批次仅 102 个原文字符，因此本案没有“全文回显过长导致失败”的证据。

## 证据文件与范围

- 指定日志：`C:/Users/12/AppData/Local/2ByteASR/logs/auto_asr_20260910_134745_47464_3e982b.jsonl`，50,222 字节；以下历史行号均指此文件，除非另有说明。
- 关联只读 HTTP 审计：`C:/Users/12/AppData/Local/2ByteASR/logs/llm_invocations.jsonl`。本次 UTC `05:51:25` 等于北京时间 `13:51:25`。
- 用户缓存根：`C:/Users/12/AppData/Local/2ByteASR/cache/86c848c39f1e60ac4f684c49`。只通过 `Path.read_text/read_bytes` 读取，未调用会更新用户目录 mtime 的缓存命中函数。
- 脱敏机器证据：[ASR_SENTENCE_ROUTING_EVIDENCE.json](../../../../tmp/caption-audit-20260910/ASR_SENTENCE_ROUTING_EVIDENCE.json)。含日志行号、缓存文件哈希、当前/dist 源码哈希、批次范围/字数、离线路由及 deadline 结果；不保存原始字幕正文、凭据或认证来源。
- 可复现脚本：[asr_offline_audit.py](../../../../tmp/caption-audit-20260910/asr_offline_audit.py)，调用当前生产函数，Provider/HTTP sender 在发送前截获并终止。凭据 reader 与 settings loader/saver 在导入 core 前换成内存夹具，APPDATA/LOCALAPPDATA 定向到 tmp。当前与历史 dist 的 `grouping.py`、`polishing.py`、`cache.py` 字节完全相同；`ai_providers.py`、`provider_service.py`、`llm_config.py` 不同，均分别检查。两个根入口在 dist 中非普通 `.py` 文件，本轮未解包/启动 EXE 验证内嵌 code object，不把当前 core 哈希当作历史包身份。

## 八个问题逐条回答

### 1. Stage 8 与 Stage 9 的最终配置/transport 是否完全相同？

**否，已有反证。** 日志第 2 行仅记录动态配置快照：两者 provider=`deepseek`、model=`deepseek-v4-pro`、base_url=`https://api.deepseek.com/v1`，没有 ai_service、profile、transport、protocol 或 adapter class。它不能代表 Stage 9 真正消费的 settings 对象。

| 项目 | 历史 Stage 8 | 历史 Stage 9 |
| --- | --- | --- |
| 配置/UI 展示 | DeepSeek / deepseek-v4-pro | 同样展示 DeepSeek / deepseek-v4-pro |
| 实际可证明路径 | `post_chat_completion` → `requests.post` | 共享 broker → `CLIProvider.complete` 进程等待路径 |
| endpoint host | `api.deepseek.com` | 未记录；CLI 内部的网络 endpoint 不可见 |
| protocol | HTTP `chat.completions` | CLI completion，不能用 profile 的 API protocol 当作 HTTP 证据 |
| 历史 adapter subclass/model | HTTP 已证实 | Grok/Antigravity 等具体 subclass 和 CLI model 缺证 |
| HTTP status | 4 次 200 | 无对应 HTTP 审计记录 |

当前离线生产路径重放：初始 Grok 4.6 → 调用真实 `configure_runtime_llms` 切 DeepSeek → Stage 8 截获 `http_sender(deepseek-v4-pro, api.deepseek.com)`；Stage 9 截获 `provider_for_stage(old_settings)` 得到 `grok_cli/grok-4.6`。`grouping.RUNTIME_SETTINGS is core.RUNTIME_SETTINGS` 为 false。相同最长批次经新配置的 direct adapter 截获 `OpenAICompatibleProvider/deepseek-v4-pro`，messages 全等；真实请求 0。

### 2. Stage 9 是否绕过共享 ProviderService？

**没有绕过；进入 broker 时给错了设置对象。**

- `moss_firered_pipeline.py:4431` 开始 Stage 8；`:4458` 开始 Stage 9；`:4468` 调用兼容门面的 `group_subtitles`。
- `twobyteasr/segmentation.py:1849` 兼容 wrapper 同步 batch/worker 常量，`:1858–1864` 没有同步 `RUNTIME_SETTINGS`。
- `twobyteasr/grouping.py:9` 星号导入捕获旧设置；`:367` `group_llm_settings()` 读取动态 core 用于打印；`:368` 却把旧 `RUNTIME_SETTINGS` 传给 `provider_for_stage`。
- `subtitle_core.py:421–423` 的 `group_llm_settings` 在其定义模块读取动态设置；`:439` 深拷贝、`:469` 整体重绑设置对象。
- `twobyteasr/polishing.py:213–216` 明确动态取 `_core.RUNTIME_SETTINGS`；API 分支 `:252` 直接调用 HTTP sender。CLI 分支才走 broker。
- `twobyteasr/ai_providers.py:1401–1410` → `GLOBAL_PROVIDER_SERVICE.client_for_stage`；`:1381` 的 `adapter_for_stage` 按传入设置解析真实 transport。
- `twobyteasr/llm_config.py:711–773` 解析 active profile、统一模型与 endpoint；`:755` CLI 不应拿 API key/endpoint；`:768` HTTP 构造最终 URL。解析函数本身无法判断调用者传入的是过时对象。

这不是“断句功能被硬编码到 CLI”，也不是 DeepSeek HTTP 被错误命名为 CLI。根因是对象所有权失配；同一函数返回值用于日志，另一个旧对象用于发送。

### 3. “AI CLI 请求超时”究竟是什么？

四个历史最终 fallback：第 96、97、101、106 行，批次 4/3/5/6，类别均 `timeout`、文字均 `AI CLI 请求超时。`。

实际 dist `twobyteasr/ai_providers.py:975` 的 `CLIProvider.complete` 启动子进程，`:1033` 计算 deadline，`:1039–1053` 超时后停止子进程、收集输出并抛出该错误。当前对应为 `ai_providers.py:1087–1091` 将 `_run_cli_command` 的 `subprocess.TimeoutExpired` 映射到该错误。HTTP adapter 的 429/5xx、空响应、schema、文本校验有不同分支，并未统一映射到“AI CLI”。

因此这些最终错误可归入 **CLI total_timeout（请求真正可用预算还可能被 broker 队列缩短）**。没有证据把它们归因为 HTTP connect/read、429、503、空响应或改字拒绝。历史每次尝试的 raw output 和 last activity 缺失，无法判断 CLI 超时时是在排队、推理、生成、工具等待还是退出收尾。

### 4. 四路并发共享了什么？

- `grouping.py:832–851` 外层 ThreadPoolExecutor 最多 4 个批次 job，日志第 81 行证实 7 批/4 workers；Stage 8 为 4 批/4 workers，第 64 行。
- 当前 `provider_service.py:334` 和历史 dist `provider_service.py:297` 的全局 broker 默认均只有 **2 个 worker**，不是 4 个真正同时运行的 transport。
- Stage 9 同设置/sender 的批次复用一个 `_ProviderRuntime` 和 adapter，当前 `provider_service.py:350–379`、`:413–438`；共享 PriorityQueue、health/circuit、ResourceGovernor。没有覆盖整个 complete 的串行锁；同 CLI 账号可能有两个并行进程。
- `resource_governor.py:69–73` 播放/拖动期间允许的 AI 后台活动数还会降到 1；本次历史是否触发缺证。
- Stage 8 的 HTTP 分支不经过 broker，`llm_adapter.py:413–423` 使用顶层 `requests.post`，未复用显式 `requests.Session`/共享连接池，只有调用审计落盘锁。Stage 8 四路实测成功不证明 Stage 9 使用同样并发设施。
- 每次 broker submission 有自己的 deadline，没有整个 Stage 9 共用一个 120 秒 deadline；但单次 deadline **包含自己的队列等待**。

### 5. 并发槽位等待会吃掉请求 timeout 吗？

**会，已通过离线短测证实。** `provider_service.py:689` 在入队时建立 deadline，`:700` 入队；`:720–725` governor 等待也用该 deadline；`:809–816` 开始执行时把 remaining 传入 adapter。`AIClient.complete:203` 还把 `(10,120)` 折成单一 120 秒，失去 connect/read 两段配置。

单 worker、两个 500ms 请求，首个本地假 adapter 阻塞 150ms；最近一次重放的第二个实际获配约 328ms，queue 172ms（OS 调度误差保留）。这证明预算被队列消耗，不证明历史每个失败分别排队多久；历史 queue/connect/TTFT 不能从总耗时倒算成精确值。

### 6. 是否因要求回显全文、严格验证频繁拒绝而失败？

**当前代码与这份历史 dist 都不支持该归因。** 两份 `grouping.py` 哈希相同：`:341–355` 明确禁止回显正文、要求 `{"boundaries":[...]}`；`:357–365` request 带原文、逐字索引、segments、停顿提示；`:369–371` 的“仅插入 |”是过时提示。parser 在 `:400–421` 仍兼容旧 `segmented_text`，在 `:421–438` 校验 boundaries，最终由本地从不可变原文重组。

最长真实失败批次 3，S02，10 段，原文 102 字符，范围 130.82–176.25s；其余批次为 52/52/71/86/78/4 字符。最长批在 production request builder 的离线捕获：system 2,209 字符，user 1,985 字符（本次未带真实 FireRed/保护边界 hint，故不是历史最终字节数），索引串 401 字符，output cap 4,096 tokens。估算输入规模约 2k–5k tokens，未用 DeepSeek tokenizer，不作精确 token 声明。102 个字符的合法数字边界 JSON，即使每字都切，正文也只约 320 字符；合理 5–15 个断点更短。

本历史日志没有 `structured_json_parse_error`、`text_mutation_rejected` 或相关 validator 拒绝事件。原始响应未保存，不代表校验绝不出错，只表示当前证据不能把它作为这些 timeout 的原因。后续可把现有数字 offset 做成合法 gap ID，不应把已存在的 boundaries 机制当作尚未实现的大重构。

### 7. partial cache 缺了哪些签名字段？

**模型和 base URL 已包含，protocol/transport 缺失，且签名与发送对象可能不一致。**

`cache.py:419` 先取 schema/stage/version；`:495–508` grouped 加 provider/model/base_url、字数/时长、`GROUP_LOGIC_VERSION`、runtime profile。`:632–638` batch key 为 `stable_digest({identity, stage_signature, dependency})`；dependency 在 `grouping.py:780–789` 包含 use_ai/speaker/序列化段/保护边界/FireRed tokens/speech regions。

精确生产签名离线敏感性：修改 group_model 或 group_base_url 会变签名；只改 group_protocol 或 group_transport 不变。没有独立 `prompt_schema_version`，仅全局逻辑版本间接代理 prompt 演进。更严重的是 signature 的 `group_llm_settings()` 动态读 DeepSeek，而旧 grouping snapshot 仍可调用 Grok；因此缓存可以以 DeepSeek 身份保存另一个模型的结果。

`KNOWN_ISSUES.md:172–178` 的 P1-02 是旧审查未关闭索引，其“缺 endpoint/model/协议”不能不核代码就照抄为当前事实。

成功批缓存目前存在 3 个：批 1 `897326d0…83c36`、批 2 `cb913ae4…7e077`、批 7 `cf758664…90e58`；完整名及哈希在 JSON。`cache.py:662–680` 不缓存有“断句回退”的批次；`:576–600` 整段 grouped 同样跳过 fallback。日志第 108 行证实总 grouped cache skipped，root 无 grouped.json；成功 partials 保留。这部分失败恢复机制已存在，应保留。

### 8. 两项既有 fallback 断句失败是否同源？

**不是 transport timeout 的原因；它们检验失败之后的本地分段契约。** `fallback_group:239–262` 刻意把 13–16 字超过舒适上限的段重切，`subtitle_core.py:1743` 上限 12。两项测试仍期待完整 16 字/13 字保留一条。

本轮定向运行两项，0.18s 内 2 failed/4 deselected，结果分别为 `这个终末地的单肩｜包还蛮有设计感的` 与 `这里是已经校对｜过的本地结果`；没有网络调用。第一项还暴露“单肩包”被拆开的局部退化，应另列语义风险，不能只把失败测试改绿。第二项的回退 review 类别断言已过，失败的是最终文本列表长度。

最初全文件离线运行 4 failed/2 passed，其中额外两项是读取 venv 的 `pypinyin/pinyin_dict.json` 得到 PermissionError；已保留原日志 `accuracy_consensus_offline.txt`。这些环境失败不与本次超时混合统计，未修环境、未更改测试。

## 历史时间线与批次结果

| 时间（CST） | 事件/证据 | 解释 |
| --- | --- | --- |
| 13:47:45 | 行 1–2：运行 PID 47464，来源路径 dist/2ByteASR，配置 DeepSeek | 不是当前新源码运行 |
| 13:51:23 | 行 62/64：Stage 8，4 批/4 workers | 四路 HTTP 校对 |
| 13:51:25 | 行 70/72/74/76：四批 1.339/1.390/1.751/1.778s；行 78 整段 1.885s | 对应 HTTP 200 耗时 1133.1/1334.2/1580.5/1639.2ms |
| 13:51:25 | 行 79/81：Stage 9，7 批/4 workers | UI 标签仍 API，不能代表 transport |
| 13:52:19 | 行 86–87：批 1 成功，54.358s | 保存 partial |
| 13:53:25 | 行 89–91：批 2/3/4 timeout → attempt 2 | 下一次尝试独立预算 |
| 13:54:20 | 行 92：批 5 timeout → attempt 2 | 外层 job 在较晚时间获槽 |
| 13:54:52 | 行 93–94：批 2 成功，总 206.519s | 第一次失败未破坏其他成功缓存 |
| 13:55:27 | 行 96–99：批 4/3 CLI timeout fallback，总 241.622/241.624s | 约两次 120s + 重试间隔 |
| 13:56:21 | 行 101–102：批 5 CLI timeout fallback，总 241.370s | 同上 |
| 13:56:38 | 行 103–104：批 7 成功，71.793s | 最短 4 字符批也不快，不能简单归因字数 |
| 13:56:52 | 行 105：批 6 timeout → attempt 2 |  |
| 13:58:53 | 行 106–109：批 6 fallback，总 241.395s；整段 447.954s | 成功 3、fallback 4；整段不缓存 |
| 13:58:53 | 行 115–116：final_timing 已保存，Stage 10 0.119s | 可以只读复用最终 cues 继续审计重叠 |

`cloud_batch_completed` 的 cue_count 是输入段数（grouping.py:830），不应当作输出 cue 数。最终 `final_timing.json` 是带 `data` 列表的缓存封套；root 主审计已另行检查 59 cues 的重叠，不在此重复处理。

## 观测缺口与错误分类建议

现有历史记录无法恢复每个 attempt 的 queue/connect/TTFT/last_activity、HTTP request id/CLI PID/exit、raw response 长度或 validator 首个差异。`ProviderService._record:902–914` 仅存内存 telemetry；旧 CLI `last_invocation_trace/process_trace_history` 也仅存内存。不能填造 null 字段为 0，不能从成功缓存伪造原始模型输出。

后续共享小型 request record 应先记录不可变 resolved identity，再分阶段记 `queued_at/transport_started/first_byte/last_activity/ended_at`，保持 prompt/密钥不落盘。建议明确枚举：queue_timeout、connect_timeout、read_or_idle_timeout、total_timeout、rate_limited、server_error、empty_response、format_mismatch、text_mutation_rejected、parse_failure。CLI 的模型处理、子进程退出和 broker 排队应分别计时；HTTP 状态/request-id 与 CLI pid/exit 分不同字段。429/503 以后遵从 Retry-After 有限重试，不在本轮凭空诊断它们已发生。

soundfile/torchaudio 缺失、transformers 警告及 MOSS 乱码都不解释“校对 HTTP 成功，断句旧 CLI 超时”的路径分裂；作为独立环境问题即可。

## 下一轮唯一推荐垂直切片：Stage 9 真实配置与 transport 固定、最小可观察性

首先只让 Stage 9 用本批冻结的当前 resolved settings；日志、发送、缓存由同一身份产生。继续保持现有 boundaries 协议与成功 partials；不先调长 120/300 秒，不猜测把 DeepSeek 并发 4 改成 1/2，不在此切片同时改阅读时长、重叠、UI 或 V3 视觉。

| 最小文件/函数 | 计划改动（本轮未做） | 风险/回滚 |
| --- | --- | --- |
| `twobyteasr/grouping.py::call_grouping_api/group_subtitles`，必要时 `segmentation.py::group_subtitles` | 单次运行捕获动态 core 设置的不可变快照；打印与 provider 使用同一 resolved identity | UI 中途切模型不应改变已提交批次；独立 commit 可回退，不改 Recognition schema |
| `twobyteasr/ai_providers.py::provider_for_stage/adapter_for_stage` 与 `provider_service.py::submit/_execute` | 发送前记录 configured/resolved provider、model、protocol、host、adapter、batch/attempt/request id、排队和实际执行时点；只记录元数据 | 不增加请求、不触发 CLI 登录；若统一 HTTP 进入 broker 会改变并发，首切片避免顺手统一 Stage 8 调度 |
| `twobyteasr/cache.py::cache_stage_signature/run_cached_api_batch` | 签名使用同一 resolved identity，纳入 protocol/transport/明确 prompt 版本，单独 bump grouped 版本 | 已污染身份的旧 grouped partial 不能继续冒充；保留旧文件、以新版本隔离，不删除用户 cache；polished 缓存不失效 |
| `tests/` 的短 routing/identity cases | 覆盖真实设置重绑与 broker identity，而不是只 mock 文案 | 只测必要契约；rollback 对应测试与实现一起 revert |

短验收矩阵：

1. 纯离线：初始 Grok → UI 切 DeepSeek，同批 Stage 8/9 输出 resolved identity 一致且 Stage 9 `OpenAICompatibleProvider`；DeepSeek → Grok 反向也一致；不真实登录或启动 CLI。
2. 纯离线：polish/group 独立配置与 unified 两模式；同批入队后 UI 换模型不得改变已冻结请求；打印/缓存/provider identity 相同。
3. 纯离线：host/model/protocol/transport/prompt version 任一变化都让 grouped 签名变化；此前成功缓存仍保留、失败批仍不缓存；无任何用户缓存删除。
4. 故障注入：queue 与 transport 超时分别可见，HTTP 429/503/空响应/JSON 错误与 CLI total_timeout 不混名；先验证分类，不同时重写 retry 策略。
5. 修复后最多一个授权的真实 DeepSeek 请求：只重放已存在的最长失败 batch 3（并发 1）确认 API path、HTTP status/TTFT/response bytes 与 validator 通过；必要时再作 direct same-request 对照，总计仍不超过用户规定三次。不要重跑 Stage 1–8。若失败先按真实分类归因，才考虑并发/timeout 参数。

待确认假设：历史启动时的旧 settings 很可能是 CLI profile；具体是哪个厂商与模型未知。broker queue 缩减预算可能放大失败，但本次历史 queue 明细缺失。审计已足以先修路由身份，无需为了补满三次诊断额度外发字幕。

IMPLEMENTATION NOT STARTED — WAITING FOR USER REVIEW
