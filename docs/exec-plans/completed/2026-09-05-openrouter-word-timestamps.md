# 2026-09-05 OpenRouter 字级时间戳通道（第三十七轮）

## Goal

用户指路：MAI 本身有字级时间戳——按 OpenRouter 官方示例改用 JSON `input_audio` 请求
`verbose_json` + `timestamp_granularities: ["segment","word"]`（MAI 路由 Azure 可开
diarization）；FireRedVAD 作切块与静音兜底；**用户主动选择后才启用，不换默认**。

## 官方口径（OpenRouter STT 文档）

- 端点仍是 `POST /api/v1/audio/transcriptions`（MAI-Transcribe-2 不能走 chat/completions）；
  请求体二选一：multipart file 或 **JSON `input_audio: {data: <base64 raw>, format: wav}`**。
- `response_format: verbose_json` + `timestamp_granularities: ["segment","word"]` → 响应
  顶层 `text/segments/words/usage`；words 项 `{word, start, end, speaker?}`。
- `provider.options.azure.diarization.enabled` 可开说话人标注（Azure 给 phrase 级，
  OpenRouter 贴到 segment/word）。
- 部分模型（mai-transcribe-1.5、gpt-4o-transcribe）会 400 拒收 verbose_json → 需降级链。
- multipart 上限 25MB、上游 60s 超时 → 我们 10s 短块无虞。

## 实现

1. 新 preset `openrouter_word`（ui.ASR_API_PRESETS：short "OpenRouter·字级"，
   protocol `openrouter_verbose_json`，同端点同默认模型）。
2. `call_qwen_asr_api` 新分支：JSON 体（model/input_audio/response_format/
   timestamp_granularities/provider diarization），Bearer 头；**400 降级链**：
   先撤 granularities+diarization → 再撤 verbose_json（plain json）。
3. 协议白名单四处：settings.py `_merge_known_settings`、ui persist、llm_config
   validate、asr 分发。
4. 工坊新卡 `mai_transcribe_2_word`（api 组，深蓝底 Microsoft 图标，"字级时间戳 · 手动
   选用"）+ 排序 + 场景文案 + 参考指数（primary/api = (93, 88)）。
5. `_api_transcription_rows` 字段容错：word 文本接受 `text` 或 `word` 键（官方 word 项
   用 `word`）。
6. 字级链路复用三十五/三十六轮基建：`_extract_transcription_words`（word 键已支持）→
   tokens 绝对偏移 → `build_alternate_primary_segments` 真 WordUnit → 断句按真字时切。
   FireRedVAD 切块与静音兜底不变（同一 "api" 主力路径）。

## Acceptance criteria（全过）

- [x] 请求体守护：JSON 通道不用 multipart；input_audio.format=wav 且 base64 解码为
      RIFF；granularities=["segment","word"]；diarization.enabled=True；Bearer 头
- [x] 400 降级链：撤粒度 → 撤 verbose → plain json（三次调用体序列断言）
- [x] 字级解析端到端：words → tokens 绝对时间；真字时长不等宽（对照匀速平摊）
- [x] 校验白名单：validate/persist/settings 加载器均接受新协议与 provider
- [x] 工坊卡注册（MODELS/排序/指数）
- [x] 回归：round32-37 + workshop + settings + schema contract 等 155 绿
- [x] EXE 重建入位 dist（identity=3a167f5 Dirty=False、1343MB/15637 文件、
      120s 冒烟存活+标题正确+干净退出、swap 后 18s 复验+frozen identity 复核）

## Progress

全部任务完成，本 plan 随三十七轮收尾移入 completed/。

## Findings

- 响应 word 项字段名是 `word`（不是 `text`）——三十五轮的解析器已写
  `item.get("word", item.get("text"))`，本轮再给 `_api_transcription_rows` 加了同款容错。
- `WorkshopModel` 第二字段名是 `role`（"api"），无 `group` 属性。
- settings 加载器内部名 `_merge_known_settings(defaults, payload)` 返回 `(result, warnings)`。

## Decisions

- 不换默认：openrouter（multipart）保持原样，新通道完全 opt-in（设置/密钥窗/工坊卡）。
- diarization 跟随用户示例默认开启（仅影响响应内 speaker 标注，本期不接说话人轨）。
- 降级链保留三十五轮语义：任何一层降级后跨重试记忆，不再重复试高配形态。

## Non-goals

- 不把 word speaker 接入说话人分轨（MOSS 域）。
- 不动 Azure multipart 通道与复核路径。
