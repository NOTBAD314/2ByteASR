# 2026-09-03 ASR 云端阶段预检 + Grok 登陆校对 + 仲裁提速

## 背景（用户实录）

用户跑 31 分钟音频（s4前瞻.wav，run 日志 `auto_asr_20260903_035623_37496_eca757.jsonl`）：

- 阶段 6 Qwen 复核 04:19:20 完成后，**8 分 14 秒无日志**——三路仲裁（本地双模型共识等）单核计算，
  用户看到"卡在全文断句"、CPU 总占用仅 ~5%（单核满载）。
- 04:28:48 阶段 8「云端模型受限校对」才报 **"字幕校对模型缺少 API 密钥"**，整轮 30 分钟作废。
- 用户 `ai_service=grok_account`（Grok 登陆，polish/group transport=grok_cli）——但识别管线
  polish/group 只会 HTTP `post_chat_completion`，**grok_cli 传输从未在管线侧实现**，Grok 登陆用户必炸。
  （Studio AI 侧 `ai_providers.GrokCLIProvider` 早已可用，`provider_for_stage()` 工厂现成。）
- 「重试失败项」 blindly 重排队，失败原因是缺密钥时也不引导配置，用户只能反复失败。
- 取消后管线线程卡死在 `_probe_torch_runtime` 的 `subprocess.run(timeout=35)` 排空路径
  （子进程已死、reader 线程永阻塞；py-spy 证据 2026-09-03 04:32）。

## Goal

1. polish/group 支持 grok_cli 传输：Grok 登陆用户开箱可用（复用 `provider_for_stage`）。
2. 开跑前（t=0）预检云端端点/CLI 登陆：配置缺失立刻报可行动错误，不再浪费 GPU 时间。
3. 仲裁热点提速 + 进度输出：消除 8 分钟静默期；真多核不在本轮（见 Non-goals）。
4. 重试失败项识别"配置类失败"并引导打开 AI 配置，而非盲目重试。
5. torch 探测子进程挂死加固（超时杀进程树 + 有界排空）。

## Non-goals

- 全管线多进程并行（GPU 阶段已 2×GPU 并行；仲裁经算法优化后预计秒级，多进程收益小、复杂度高，
  如仍慢再立项）。
- FireRed/Qwen 结果缓存粒度调整（本轮不动缓存契约）。
- 修改用户数据 schema / settings schema。

## Acceptance criteria

- [x] grok_cli 传输下 `call_correction_api` 走 `provider_for_stage().complete()`，
      无 API 密钥不再报"缺少 API 密钥"；HTTP 路径行为不变（回归测试）。
      （grouping 原生已支持，无需改动。）
- [x] `check_runtime` 在阶段 1 之前：HTTP 端点缺模型/密钥/地址 → 立即抛错；grok_cli 未登录/未安装 →
      立即抛错（含修复指引）。带配置缺失的队列在秒级失败而非 30 分钟后。
- [x] `reference_consensus_edits`：phonetic_text 记忆化 + 每参考跨度/音串只算一次；
      200 字×242 段基准 <5s（实测 ~0.2s）；`apply_reference_consensus_corrections` 进度输出。
      等价性 300 组同音用例 0 mismatch。
- [x] `_retry_failed_items`：失败原因属配置类（密钥/模型/地址/CLI 登陆）时弹框引导打开 AI 配置，
      提供"仍要重试"；其余照旧直接重试。（逻辑单测覆盖；弹框 headed 验证归入冒烟。）
- [x] torch 探测：超时后 `stop_process_tree` + 有界排空，不再永久阻塞（孙进程持管道回归测试覆盖）。
- [x] 相关测试全绿（offscreen）；dist EXE 重建并冒烟。
      （新套件 13/13+回归绿；EXE 重建至 dist-staging（sha=14625b5，Dirty=False，375 文件，
      内容级冒烟：polishing/processes/moss_firered_pipeline/text_similarity 四处修复均在包内）。
      **换入 dist 需用户先退出正在使用的旧实例**：`powershell -ExecutionPolicy Bypass -File scripts\swap_staged_build.ps1`。）

## Current state

- 调查完成（见背景），代码位点全部定位：
  - `twobyteasr/polishing.py:208` validate_endpoint（HTTP 假设）；`call_correction_api` 重试循环。
  - `twobyteasr/grouping.py:257` call_grouping_api（同为 HTTP）。
  - `subtitle_core.py:382` polish_llm_settings / :414 group_llm_settings。
  - `twobyteasr/ai_providers.py:1262` GrokCLIProvider、:1349 adapter_for_stage、:1365 provider_for_stage。
  - `twobyteasr/correction_safety.py:64` reference_consensus_edits（热点）、`text_similarity.py:22` phonetic_text（无缓存）。
  - `twobyteasr/ui.py:5275` _retry_failed_items。
  - `twobyteasr/hardware.py:215` _probe_torch_runtime、`processes.py:522` stop_process_tree。
- 用户进程 37496 仍挂死（探测卡死），需用户重启应用获得新版。

## Tasks / Findings / Decisions / Blockers / Progress

### Findings（实施中发现）

1. **断句（grouping）早已支持 grok_cli**：`call_grouping_api` 走 `provider_for_stage`
   （grouping.py:361），只有 polish 直连 HTTP——本轮只需给 polish 补桥。
2. **提速重构的陷阱：参考去重**。第一版 `spans_by_reference` 用字符串做 dict 键，
   FireRed/Qwen 文本完全一致时（最强共识）两票被压成一票全部拒绝。等价性测试
   （同音字 300 组，652 处采纳）抓到后改为"按列表投票、按值缓存"。教训写进函数注释。
3. **grok_account 规格默认 model 为空**（模型来自用户 profile）：CLI 分支不能硬性
   要求模型名，空 = CLI 默认模型。
4. **HTTP 路径必须保持原样**：第一版把 HTTP 也切到 provider broker，导致
   patch `requests.post` 的既有测试全部失效（端点由真实机器设置解析）。收敛为
   仅 CLI 传输走 broker。
5. **UI 会整体重绑 `subtitle_core.RUNTIME_SETTINGS`**（ui.py:4049）：star-import 的
   绑定会过期，新代码一律 `import subtitle_core` 后取模块属性。
6. **挂死探测的真实机理**：Python 3.10 Windows 上 `Popen.communicate` 在子进程已退出、
   孙进程持有管道写端时会在 join reader 线程上无限阻塞——`subprocess.run(timeout=)`
   的超时后排空同样中招。修复用手动 pump + 有界 join。
7. 测试偶发：`test_environment_preflight`（KI-11 环境超时类）与 `test_ui_polish_round`
   （KI-6 GDI/segfault 类）在本机同进程跑仍偶发进程级崩溃，单文件重跑即绿；
   `test_custom_service_keeps_flat_transport_authority` 为存量失败（已入 KI-11 表）。

### Progress

- [x] 修复C：`phonetic_text` LRU（131072）+ `reference_consensus_edits` 提火（跨度/全句音串
      按值算一次、投票按槽位）+ `apply_reference_consensus_corrections` 进度输出与计时事件。
      等价性：同音字 300 组 0 mismatch / 652 处采纳；200 字×242 段基准 <0.2s（旧外推 ~30s+，
      真实音频曾 8 分钟静默）。
- [x] 修复A：polish CLI 传输走 `provider_for_stage`（与断句同构），HTTP 保持
      `post_chat_completion`；`CLIProvider.complete` 加 30k 字符 argv 预算守卫。
- [x] 修复B：`check_runtime` 末尾 `_preflight_cloud_stages`——HTTP 缺模型/地址/密钥、
      CLI 未安装/未登录在 t=0 抛可行动错误（含"完成登录或改选 DeepSeek"指引）。
- [x] 修复D：`_is_ai_config_failure`（main_ui_helpers）+ 重试失败项配置类失败弹框引导
      打开设置页 AI 面板（`_open_ai_provider_config`），支持"仍要重试"。
- [x] 修复E：`run_subprocess_with_tree_kill`（手动 pump + 超时杀树 + 有界 join），
      hardware.py 三个探测位全部换用。
- [x] 新测试 `tests/test_cloud_preflight_and_fusion_speed.py` 13 项全绿（含孙进程持管道
      防挂死回归、双参考槽位投票回归、grok 会话无密钥可用、HTTP 缺钥快速失败、预检三分支）。
- [x] 回归：consensus/hardware/subprocess/provider/LLM pipeline/glossary/reentry 等套件绿；
      存量失败 1 项（KI-11 新行）。
- [ ] dist EXE 重建 + 冒烟。
- [ ] PROJECT_STATE 更新。

### Blockers

- 无。（用户当前挂死的 37496 进程需重启应用才能解除——旧 EXE 无本轮修复。）

## Decisions（补充）

- 预检语义与旧行为保持"同败不同时"：缺配置从"阶段 8 失败（30 分钟后）"提前到
  "t=0 失败"，不引入"静默降级本地校对"（避免无提示的质量下降；未来可作为开关）。
- 共识投票按槽位计数是不可妥协契约（函数 docstring 已有警告），缓存只能按值。
