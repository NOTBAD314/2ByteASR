# 2026-09-05 API 转写时间戳与文案去 Qwen 化（第三十五轮）

## Goal

用户实录（截图日志）三条反馈，全部定位到根因：

1. **「没用 Qwen/API 却显示 qwenapi」**：API 调用链的用户可见文案多处硬编码 "Qwen"——
   - `twobyteasr/asr.py:1210` `[警告] Qwen API 短块 i/N 失败`
   - `twobyteasr/asr.py:1231` `Qwen ASR API 没有成功返回任何短块。请检查 API Key、余额和网络。`
   - `moss_firered_pipeline.py:4029` 复核阶段标签 `Qwen3-ASR 局部复核`（review_backend=="api" 时也用它）
   - `moss_firered_pipeline.py:3009` `[完成] Qwen3-ASR 复核：…`（api 复核同样打印）
   - `twobyteasr/llm_config.py:338/345` 校验错误 `Qwen ASR API 缺少…请填写 DashScope API Key`
   主转写行（asr.py:1184）已用 `asr_api_display`（"OpenRouter · microsoft/mai-transcribe-2"），
   以上五处与其不一致 → 用户以为还在跑 Qwen。
2. **「文字复核没选任何模型却跑了」**：默认设置 `qwen_asr_backend="api"`（settings.py:17）
   + `enable_qwen_asr_reference=true`——开箱即在跑 API 复核；设置页显示 "API（更快、免下载，需配置
   Key）"这种泛称，用户读作"没选模型"。本轮不改默认（API 复核对无 GPU 用户是零下载默认项），
   靠文案点名服务商（OpenRouter · microsoft/mai-transcribe-2）消除歧义。
3. **「MAI-Transcribe-2 时间戳/字幕不准，~3s 才出现或换字幕」**：**调用侧问题，不是模型问题**。
   `call_qwen_asr_api` 对 openai/azure 转写协议发 `response_format=json` → 只拿纯文本、丢掉模型
   时间戳能力（MAI-Transcribe-2 官方支持字级时间戳，verbose_json 至少返回 segment 级）。
   每块（≤25s）整段文字成为一条 cue（start/end=块边界±0.2s pad），下游
   `build_alternate_primary_segments` 走 `_distributed_words` 按字数**匀速平铺**（pipeline:2317），
   真实语速（burst+停顿）与匀速假设的偏差在块中段累积到秒级 → 出现/换字幕延迟 ~3s。

## Non-goals

- 不改 `qwen_asr_backend` 默认值、不改 settings schema。
- 不动 DashScope 多模态协议（它没有时间戳语义）。
- 不做 Azure Speech 批量转写原生 API（另一条通道，后续如需字级 diarization 再评估）。
- 不调并发数（429 是服务商限流，靠文案+重试现状说明）。

## Acceptance criteria

- [x] openai/azure 转写协议请求 `response_format=verbose_json`；服务商 400 拒收时同次尝试自动降级
      `json`（行为不回退于现状）。（test_round35 ×2）
- [x] verbose_json 带 segments 时：**每段一条 reference 行**（start/end=块内相对时间+块绝对偏移），
      段内 words（如有）作为 tokens 直通 `WordUnit`（pipeline 3022-3041 已支持），
      不再整块单行 + 匀速平铺。（test_round35 + 进程内 sanity：真段→真 cue/真 WordUnit，
      对照旧行 25s 块 14 字匀速）
- [x] 200 但空文本（无人声块）：转写协议**不再当失败重试**，返回空行集合（游戏 BGM/静音段常态）。
- [x] 全部短块失败时错误文案含 `asr_api_display` 名（不再是 "Qwen ASR API"）；检测到 429 时
      追加限流提示。（test_round35）
- [x] 复核阶段标签与完成日志在 review_backend=="api" 时显示 "在线 ASR API 文字复核（服务商 · 模型）"。
      （moss_firered_pipeline stage_label + attach 完成日志守护）
- [x] llm_config 校验文案不再点名 Qwen/DashScope（按 endpoint.provider 提示）。
- [x] API 主力链路的增量 manifest 与 primary 缓存签名 bump（`api_timing=verbose_json_v1`），
      旧行为缓存不复活。
- [x] 既有测试更新 + 新增守护测试通过（offscreen）。

## Current state

- 诊断完成（见上）。未动代码。

## Tasks / Progress

- [x] 根因定位（文案 5 处 + json 无时间戳 + 匀速平铺链）
- [x] asr.py：verbose_json 请求/400 降级、`_api_transcription_rows` 段级展开+tokens、
      空块不报错、429 文案、五处文案去 Qwen 化（1210/1231/1430/复核失败外壳/主力失败透传）
- [x] moss_firered_pipeline.py：api 复核 stage 标签、attach 完成日志、
      增量 settings+primary 缓存签名 `api_timing=verbose_json_v1`
- [x] llm_config.py：校验文案按 provider（去 Qwen/DashScope 点名）
- [x] tests：test_qwen_asr_api.py / test_round32_model_workshop_api.py 适配 dict 返回；
      新增 tests/test_round35_api_timing_naming.py（9 项守护）
- [x] 端到端 sanity：verbose_json 行 → build_alternate_primary_segments → 真 cue 边界 +
      真 WordUnit（对照旧行 25s 块 14 字匀速平铺）
- [x] PROJECT_STATE.md 更新、EXE 重建入位 dist（identity=119e8a5 Dirty=False、
      1343MB/15637 文件、staging 120s 冒烟存活+标题正确+干净退出、swap 后 18s 复验+
      frozen identity 复核；首跑 exit-0 为用户端实例在跑触发单实例让位，复跑过）

## Progress

全部任务完成，本 plan 随三十五轮收尾移入 completed/。

## Findings

- `build_qwen_asr_chunks`（asr.py:977）：VAD 区间合并 ≤25s + 双侧 0.2s pad；增量主力路径传入
  的 speech_regions 是整块 [0,45s] → 切成 25+20 两条（用户日志 "2 路并发""短块 1/2" 的来源）。
- `build_alternate_primary_segments`（pipeline:3013）：row 带 tokens → 真 WordUnit；无 tokens →
  `_distributed_words` 匀速平铺。只要 API 行带 tokens/分段即整链吃到真时间。
- `attach_qwen_review_evidence` 按时间重叠匹配，多条细分段行兼容。
- OpenRouter `/api/v1/audio/transcriptions` 与 Azure OpenAI 部署端点均为 OpenAI 兼容，
  verbose_json 至少 segment 级时间戳；`timestamp_granularities` 主要 whisper-1 支持 → 不发该参数，
  words 有则用、无则段级兜底。
- 用户日志中 `Qwen3-ASR 复核模块`/`Qwen API 短块 1/2 失败` 即本次五处硬编码之二；
  `[使用 OpenRouter · microsoft/mai-transcribe-2]` 行证明 display 机制已存在，只是没铺全。
- 主力路径（backend_override）api 失败原先被 transcribe_qwen_reference 外层 except 吞成空结果
  （三十一轮只给 sensevoice/funasr 修过）→ 本轮 override 一律透传。
- **HEAD 存量失败（stash 复现，非本轮回归，勿顺手修）**：test_accuracy_consensus 2 例
  （cloud failure 标记）、test_module_layout 1 例（subtitle_core.py 2760>2500 行）、
  test_provider_transport_unification 1 例（custom transport authority）。
- 分文件回归绿面：round32/33/34/35+qwen_asr_api+cancellation+parallel_and_review 51 绿；
  pipeline 层 19 文件与 UI 层 7 文件逐个跑，除上述存量外全绿。
- pytest 整批 `-k` 切片会触发已知 GDI 字体枚举 127 闪退 → 沿用分文件约定。

## Decisions

- 返回类型：`call_qwen_asr_api` 仅对转写协议返回 dict（`{text, segments, words}`），dashscope 与
  json 降级路径保持 str —— 调用方只有 `_transcribe_qwen_api` 与两处测试。
- 空块=合法：仅转写协议；dashscope 空文本维持报错重试（其空响应历史上是错误信号）。
- 缓存签名只对 backend=="api" 加键，避免全量增量缓存作废。

## Blockers

- 无（EXE 重建按惯例收尾轮统一做）。
