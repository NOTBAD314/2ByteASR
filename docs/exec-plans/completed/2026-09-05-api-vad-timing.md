# 2026-09-05 API 主力真 VAD 切块 + 完成后入口去工作台（第三十六轮）

## Goal

用户两反馈（附人工核验 SRT 对照）：

1. **识别完成后「压制字幕视频」直达导出对话框**——期望先落 Studio 编辑区调整字幕，
   确认后再从工作台内导出。
2. **API 字幕依旧严重延迟**（异环自行车 vs 9月4日人工核验：句首最多 +8s、整 5s cap
   连锁、数字串烧"12013014015 0"、"150"切缝重复）。9月4日稿=人工核对过的时间戳/字幕
   全对；说明不是模型能力问题。

## 根因（增量 manifest 实证，运行于新 EXE 119e8a5）

- verbose_json 已生效（24.8→28.62/28.96→31.24 两行是真段级时间戳），**但 MAI 的
  segment 粒度是"大停顿"级**：连续语流 20 多秒只返回一个大 segment（甚至只有 text）。
- **增量层把整块 45s 当"语音区间"传入**（`recognize_incremental` 传 `[{0,45}]`），
  `build_qwen_asr_chunks` 再按 25s 硬切 → 切缝落在连续语流中间 → 行=块边界
  （manifest：`0.0→25.2` 一行 21 句话、`31.44→45.0`、`44.5→69.7`）。
- 下游 `build_alternate_primary_segments` 无 tokens → `_distributed_words` **按字数匀速
  平铺**，断句再切 → cue 首尾相接连链（SRT 实证全部边界互咬）+ 5s cap（16.95→21.95→26.95）。
- 切缝 0.4s 双侧 pad 重叠 → 边界词两块各识别一遍（"150"重复）。
- 静音被并进行：合并规则只看跨度 ≤25s，0.2-1.6 与 5.0-6.4 会并成 0-6.6 一行，
  中间 3.4s 静音摊进字幕时间。

对照表（人工 vs 识别句首）：#3 11.383 vs 6.867（-4.5s）、#13 34.433 vs 40.300（+5.9s）、
#14 36.350 vs 44.500（+8.1s）——跨静音匀速摊派的典型症状。

## Fix

1. **API 主力不再走增量**（`INCREMENTAL_PRIMARY_BACKENDS` 去掉 "api"，提为模块常量）：
   全量路径先 FireRedVAD/轻量 VAD 拿真实人声区间，再 `transcribe_primary_reference`。
   代价：API 主力失去流式 provisional（此前流的也是块边界垃圾数据）。
2. **API 主力 10s 短块**（`QWEN_ASR_API_CHUNK_SECONDS=10.0`，仅 backend_override=api）：
   MAI segment 粒度粗 → 块越短匀速兜底误差上界越小；短上下文显著改善数字串烧。
   API 复核保持 25s（只要文字）。
3. **切分缝不互 pad**：同一区间的切分缝边界精确相接，pad 只留区间外侧（"150"重复根因）。
4. **gap>1s 的相邻 VAD 区间不合并**（`max_merge_gap_seconds=1.0`，仅 API 主力）：
   静音不再被摊进字幕时间。
5. primary 缓存签名 bump `api_timing=vad_10s_v2`；主力阶段标签带服务商名。
6. **完成后主按钮落 Studio 编辑区**（`_open_render_from_result` mode="edit"、
   source="completion_studio"，tooltip 同步）；导出仍可从工作台内发起。

## Acceptance criteria（全过）

- [x] 切缝精确相接无重叠（guard）；10s 参数切分正确（guard）
- [x] gap 约束：0.2-1.6 与 5.0-6.4 不再并成一行（guard：静音内部覆盖=0）
- [x] override=api → 10s 块；复核保持 25s（guard）
- [x] api 不在 INCREMENTAL_PRIMARY_BACKENDS（guard）
- [x] 完成按钮 mode=edit（guard）
- [x] 端到端仿真（真实 VAD 模式 + MAI 式大 segment 响应）：行紧贴语音区间，
      全部 ≤10.4s，静音覆盖 <0.6s（旧行为 0→25.2 跨三段静音）
- [x] 回归：round31/32/33/34/35 + qwen_asr_api + cancellation + schema_contract
      （适配 **kwargs 新签名）+ primary_backends 等 99 绿
- [x] EXE 重建入位 dist（identity=b36b7a9 Dirty=False、1343MB/15637 文件、
      120s 冒烟存活+标题正确+干净退出、swap 后 18s 复验+frozen identity 复核）

## Progress

全部任务完成，本 plan 随三十六轮收尾移入 completed/。

## Findings

- **字级时间戳为何没用上**：OpenRouter 通道 verbose_json 只回大停顿级 segment（words
  未回）；三十五轮的段级展开对"连续语流"无效——必须靠"行边界=真实语音边界"兜住。
- 9月4日.srt 与异环自行车.srt 的逐句对照表（见根因节）是匀速摊派的直接证据。
- `test_renderer_restore_waits_for_visibility` 在 HEAD 上即闪断（3 跑 1 败，offscreen
  可见性时序），非本轮回归；test_module_layout subtitle_core 2760>2500 为 HEAD 存量。
- `_transcribe_qwen_api` 展开行数变化后 `[完成]` 日志改为"N 条文字（M 个短块）"。

## Decisions

- 放弃 API 主力的流式 provisional（垃圾数据流了不如不留）；分析稿 API 用户同样受益于
  全量 VAD 路径。
- 10s/1.0s 为常量不做设置项（先验证效果；成本≈不变——按音频时长计费，少发了静音）。
- 不做切缝相邻行文本去重（VAD 化+无互 pad 后切缝落在停顿处，重复源头已除；错误的
  首尾裁剪比小重复更糟）。

## Non-goals

- 不接 Azure Speech 批量转写原生 API（字级+diarization 通道，后续如需再评估）。
- 不动本地模型 25s 切块与复核路径。
