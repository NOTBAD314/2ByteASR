# 2026-09-05 转写风格选项 + Qwen-Audio 通道检查（第三十九轮）

## Goal

用户两项指令：
1. **转写风格选项**：verbatim 保留「嗯、那个、口误」适合合规/质检；clean 去语气词
   适合字幕和纪要——用户可自行选择。
2. **检查 Qwen-Audio-3.0-ASR**：查官方文档确认字级时间戳与说话人分离怎么接入、
   现有接法有没有问题。

## 官方文档结论

- **MAI（Azure Fast Transcription）**：`modelOptions.transcribeStyle` =
  `"verbatim" | "clean"`，**官方默认 verbatim**（合规导向）→ 我们要 clean 必须
  显式传。经 OpenRouter 以 `provider.options.azure.*` 原样转发（同三十七轮
  diarization 通道）。来源：learn.microsoft.com/azure/ai-services/speech-service/
  mai-transcribe（参数表 + curl 示例逐字核对）。
- **Qwen-Audio-3.0-ASR-Flash（Qwen-ASR API 参考）**：
  - 同步调用（DashScope multimodal / OpenAI 兼容——**我们现有接法**）：响应
    **无时间戳、无 speaker**；asr_options 仅 `language`/`enable_itn` 两字段。
  - 字级时间戳只在**异步 filetrans**（`/services/audio/asr/transcription` 提交+
    轮询）：`parameters.enable_words=true` → sentences[].words[]{begin_time,
    end_time,text}；句级时间戳异步固定开启。
  - 说话人分离：API 参考中 **qwen3-asr 系列无任何 speaker 字段**；用户指南提到
    的 speaker_id 属 fun-asr/paraformer 家族（同端点），Qwen-Audio 是否支持未在
    权威参数表出现。
  - **filetrans 要求公网可达 file_url**——本地切块音频无对象存储不可用。
  - 结论：Qwen-Audio 通道拿不到字级/说话人是**同步协议上限**，不是接入 bug；
    字级+说话人需求由 OpenRouter MAI 通道满足（三十七/三十八轮）。

## Fix

1. 设置链：`models.api_transcribe_style`（clean 默认|verbatim）——settings
   默认值+校验、persist_asr_configuration 校验透传、configure_runtime_asr 写入、
   `qwen_asr_endpoint_from_settings` 携带 `style`。
2. 请求体：OpenRouter JSON 通道 `provider.options.azure.modelOptions.
   transcribeStyle`（clean 显式传）；**400 降级链扩到四步**：撤粒度→撤 verbose→
   撤 provider 路由项（diarization/transcribeStyle 被拒的最终兜底）。
3. dashscope 请求体修正：删文档外 `enable_lid`（asr_options 仅留
   enable_itn/language）。
4. **verbatim 本地门控**：`resolve_isolated_single_character_cues` 在
   api_transcribe_style=verbatim 时孤立语气词（嗯/啊/哦…）保留为独立 cue
   （复核项"逐字模式保留语气词"），clean 维持省略。
5. UI：识别设置 ASR 面板新增「转写风格」下拉（清爽/逐字 verbatim），tooltip
   说明两侧语义。

## Acceptance criteria（全过）

- [x] verbatim/clean 请求体守护（transcribeStyle 显式传；缺省=clean）
- [x] 400 四步降级链（provider 最后撤）
- [x] dashscope 无 enable_lid；endpoint/style/settings/persist 四层透传
- [x] verbatim 保留孤立语气词 / clean 仍省略（SubtitleCue 级守护）
- [x] 回归 111 绿（round32-39+editorial_rollback+settings+studio）
- [x] EXE 重建入位 dist（用户端退出后与三十八轮合并重建：identity=2ba5ba9
      Dirty=False、1343MB/15638 文件、120s 冒烟+swap 后 18s 复验+frozen
      identity 复核）

## Progress

全部任务完成，本 plan 随三十九轮收尾移入 completed/。

## Findings

- 官方 verbatim 默认意味着此前 MAI 返回本就含语气词（"哈哈好像是的哎"），
  clean 需显式请求——本轮起默认显式 clean。
- `resolve_isolated_single_character_cues` 读设置走 `subtitle_core.RUNTIME_SETTINGS`
  运行时引用（star import 的模块级副本会滞留旧值）。
- filetrans 不可用的根因是 file_url 公网要求，不是模型能力——若未来需要，
  需接对象存储或 OSS 中转（记 Non-goal）。

## Non-goals

- 不为 Qwen-Audio 接对象存储/异步 filetrans。
- verbatim 不改校对 prompt（校对本就"不删除口语重复"，规则 5 已兼容）。
