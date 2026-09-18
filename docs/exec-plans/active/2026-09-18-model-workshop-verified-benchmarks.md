# 2026-09-18 · 模型工坊：联网核实资料 + 基准组相对评分替换占位值

## Goal

模型工坊卡片上的"准确度/速度"分数不再使用硬编码占位值（`_REFERENCE_INDICES`），改为基于
**联网核实的、同一来源同一协议的基准组（comparison group）**换算的相对分（1–100）：

- 同组最佳 = 100；`分数 = round(100 × sqrt(最佳/当前))`（错误率类，越低越好）或
  `round(100 × sqrt(当前/最佳))`（吞吐类如 RTFx，越高越好）。
- 分数绑定：比较场景 + 基准组 + 参照集合 + 公式版本（`rel-sqrt-v1`）。
- 场景入口收进现有「排序与筛选」弹层；时间轴角色"准确度"改显"对齐精度"（AAS，不与 CER/WER 混算）。
- 技术说明补齐缺失 Benchmark、修正过期数字、展示评分依据与来源。
- 无同组数据 → 显示"暂无同组数据"，不换算成任何分数。

## Non-goals

- 不重写 ASR runtime、不切换用户当前模型组合、不动 FLV 音画同步/播放器。
- 不自动下载/卸载模型；不新增复杂 provider（新方案只作为已核实候选记录）。
- 不把不同硬件/协议的官方 RTF 合并成速度榜（官方 RTF 仅作参考行）。
- 不调用收费 API 跑测试；本机速度一律"待本机实测"。

## 现有数据入口（盘点结论）

| 层 | 位置 | 现状 |
|---|---|---|
| 模型注册 | `twobyteasr/model_workshop.py` `MODELS`（18 个 key，含 API 卡） | capabilities 元组的数字为硬编码展示位 |
| 占位评分 | `model_workshop.py:1121` `_REFERENCE_INDICES`（按角色 accuracy/speed） | **占位**，卡片/详情/技术说明全部走它 |
| 原始 Benchmark | `twobyteasr/model_evaluation_metadata.py` `_TECHNICAL_PROFILES` | 2026-08-15 核对的官方数字，`comparison_group` 恒空 → `_relative_metric_score` 从不生效 |
| 排序 | `_ordered_models()`：CANONICAL_MODEL_ORDER / size | 不吃分数（推荐徽章=产品选型，非跑分第一） |
| 测试 | test_p17 / test_round37 / test_model_detail_technical_ui 断言占位值 | 需随数据层替换更新 |

## Acceptance criteria

1. 评分引擎纯函数：同组最佳=100；错误率变差→分数不升；RTF 变大/RTFx 变小→速度不升；
   零值/非法/缺失→不计分；整数同分保留未取整值；单模型组不显示分数；筛选/搜索/安装态不影响分数。
2. 覆盖表内全部 18 个注册模型：有组→分数+原始指标+场景+证据状态；无组→"暂无同组数据"。
3. 技术说明弹窗含：官方 Benchmark 原始记录（修正后）、评分依据（组/公式/来源/核实日期）、
   官方能力 vs 当前接入状态；来源链接可打开。
4. 评分数据随包内置，断网可打开工坊；渲染路径无昂贵计算（预计算 dict）、无联网。
5. 新旧配置兼容：模型选择/安装状态/下载键不变；`_REFERENCE_INDICES` 删除后三个存量测试同步更新。
6. UI：offscreen 渲染卡片+详情+技术说明+深浅主题截图人工核验，无布局破损。

## 联网核实记录（2026-09-18，全部官方来源）

### 同表横评组（可直接构成比较组）

| 组 | 场景 | 来源 | 条目（注册模型） | 外部参照 |
|---|---|---|---|---|
| zh_mandarin4_firered | zh | FireRedASR2S README | firered_llm 2.89 / firered 3.05 / qwen_local 3.76（CER%，普通话4集均） | Doubao 3.69、Fun-ASR-7.7B(闭源) 4.16 |
| zh_dialect19_firered | zh_dialect | 同上 | 11.55 / 11.67 / 11.85（方言19集均） | Doubao 15.39、Fun-ASR-7.7B 12.76 |
| zh_ws_net_qwen | zh | Qwen3-ASR README | qwen_local 4.97 / funasr_nano 6.35 | whisper-v3 9.86、GPT-4o 15.30、Gemini-2.5-Pro 14.43 |
| zh_ws_meeting_qwen | zh | 同上 | qwen_local 5.88 | whisper-v3 19.11、Gemini 13.47、GPT-4o 32.27 |
| zh_fleurs_zh_qwen | zh | 同上 | qwen_local 2.41 / funasr_nano 3.51 | GPT-4o 2.44、Gemini 2.71、Doubao 2.69、whisper-v3 4.09 |
| en_librispeech_clean_qwen | en | 同上 | qwen_local 1.63 / funasr_nano 1.68 | GPT-4o 1.39、whisper-v3 1.51、Gemini 2.89、Doubao 2.78 |
| en_openasr_wer | en | HF OpenASR 榜单口径（官方卡自报） | canary 5.63 / glm 7.03 / whisper(turbo) 7.83、groq_api 同 checkpoint 7.83 | — |
| en_openasr_rtfx（速度） | en | 同上 | canary 418 / whisper 200.19 / glm 145.28 | — |
| zh_long_aishell4_moss | zh_long | MOSS README | moss 14.84 | Gemini3 Pro 22.75、Doubao 18.18、ElevenLabs 19.58、Gemini2.5 42.70、VIBEVOICE 21.40 |
| zh_long_alimeeting_moss | zh_long | 同上 | moss 24.86 | Doubao 25.25、ElevenLabs 25.70、Gemini3 26.75、Gemini2.5 27.43、VIBEVOICE 27.40 |
| align_aas_zh_qwen | align | Qwen3-ASR README | qwen_aligner 33.1 ms | Monotonic(MFA) 161.1、NFA 109.8（WhisperX 中文无数值） |
| 单模型组（不显示分数） | zh | SenseVoice 论文 Table6 | sensevoice AISHELL-1 2.96（同表仅 whisper-small/large-v3 对照） | whisper-large-v3 5.14（≠turbo） |
| 单模型组（不显示分数） | zh | Paraformer ModelScope 卡 | paraformer AISHELL-1 test 1.95 (w/o LM) | — |
| 单模型组（不显示分数） | zh | Fun-ASR-Nano HF 卡 | funasr_nano AISHELL-1 1.80 | — |

### 数字修正（相对现有 metadata）

- Paraformer：AISHELL-1 test 1.94→**1.95**（w/o LM；w/ LM 1.68）、AISHELL-2 dev_ios 2.79→**2.80**/test_ios 2.84→**2.85**、
  WenetSpeech dev 3.43→**3.57**/test_net 7.01→**6.74**/test_meeting 6.66→**6.97**（卡片 v2.0.4 现值）；
  新增 RTF 0.0251（V100, batch=1，YAML indexing）。
- SenseVoice：README 速度倍数为图示无表 → 补论文 arXiv 2407.04051 Table 6 全套数字（AISHELL-1 2.96 /
  AISHELL-2 3.80 / WS 7.44/7.84 / LibriSpeech 3.15/7.18 / CV-zh 10.78）+ 10s 音频 70ms 延迟（Table 7）。
- whisper（turbo）：benchmarks 原为空 → 补官方 HF 卡所载 OpenASR 结果（Mean WER 7.83、RTFx 200.19、LS clean 2.1/other 4.24）。
- qwen_local：补 Qwen3-ASR README 中文集行（AISHELL-2 2.71、WS 4.97/5.88、SpeechIO 2.88、Fleurs-zh 2.41、
  KeSpeech 5.10、CV-zh 5.35、Fleurs-yue 3.98）——LibriSpeech WER 是英语集，已明确标注，不与中文 CER 混排。
- funasr_nano：补 Qwen 官方同表复测值（Fleurs-zh 3.51、LS clean 1.68/other 4.03、WS net 6.35）并与 Fun 自报值
  （2.56/1.76/4.33/6.01）并列分行，来源矛盾保留不合并。
- FireRedASR2-LLM/AED RTF 0.0681/0.0870：README 示例输出、硬件未声明 → 保留但明确"官方示例输出，非正式基准，
  不参与速度排名"。
- canary：卡称 2.5B / HF metadata 3B → 与 GLM 参数歧义同法并列标注。
- omniASR：HF 卡无准确率表 → 标注"未找到可比准确率数据"；RTF 0.092（A100/BF16/batch1/30s）保留为参考。

### 能力核实（区分官方能力 vs 当前接入）

- Fun-ASR-Nano：官方卡 TODO 明示**时间戳/说话人分离暂未提供**（2512 版）→ 复核角色，时间轴不列入。
- WhisperX：对齐默认模型不含中文（官方表无中文 Raw 数值）→ 中文候选不成立，仅英文词级。
- MOSS Pro：闭源（playground）→ 不作为候选。
- Fun-ASR-7.7B：闭源 API → 不作为候选。
- Qwen3-ASR：仅 0.6B/1.7B 两档开源（无 4B/9B）；时间戳需配 Qwen3-ForcedAligner。
- DashScope qwen3-asr-flash：同步 ≤5min、filetrans ≤12h、按语音内容时长计费（价格以官方价格页为准）。

## 新候选结论（接入优先级）

1. **Step-Audio-2 mini（本地，Apache-2.0）**：中文 CER 6 集均 3.19（AISHELL 0.78/AISHELL-2 2.16/
   WS meeting 4.87/net 4.82）、方言均 9.85；但 ~7B、需 vLLM Docker（构建 32GiB 内存）、无时间戳、无说话人 →
   中文本地质量优先候选，接入成本高，列为已核实候选。
2. **ElevenLabs Scribe（API）**：99 语言、词级时间戳+说话人；MOSS 同表 AISHELL-4 CER 19.58（多人都不是强项）；
   价格/时长限制未在官网文本核实 → 云端中文候选（次优先）。
3. **Gemini 转写（API）**：gemini-3.6-flash 可 prompt 要求说话人/时间戳（≤9.5h、1min=1920 token）；
   Qwen 官方表 Gemini-2.5-Pro 中文 WS 14.43/13.47 不突出 → 候选（低优先）。
4. **gpt-4o-transcribe（API）**：~$0.006/min；Qwen 官方表中文 WenetSpeech 15.30/32.27 落后，英语 LibriSpeech 1.39 最佳 →
   英语场景候选。
5. **豆包 Seed-ASR（火山 API）**：FireRed/Qwen 两表均列 Doubao-ASR（普通话 3.69/方言 15.39，中文 WS 缺）；
   需新增 provider → 候选（中文云端备选）。
6. **MFA（本地对齐）**：Qwen 官方表中文 Raw AAS 161.1ms（对照 qwen_aligner 33.1）→ 不推荐替换现有对齐链。
7. **NVIDIA parakeet/titan（本地英语）**：OpenASR 英语头部模型，英语专用，与本项目中文主场景不匹配 → 不接入。
8. **Deepgram Nova-3 / AssemblyAI**：英语为主、中文支持弱 → 不接入。

## Tasks / Progress

- [x] 数据入口盘点 + 测试断言定位
- [x] 联网核实（FireRedASR2S/Qwen3-ASR/MOSS/Fun-ASR/SenseVoice 论文/Paraformer/GLM/canary/omni/
      whisper-turbo/DashScope/MAI-Transcribe-2/Scribe/WhisperX/MFA/Step-Audio-2/Gemini/OpenAI）
- [x] 新模块 `twobyteasr/model_benchmarks.py`（5 场景 + 14 基准组 + sqrt 相对分引擎 +
      主组唯一不变量 + 单来源组不上卡）
- [x] `model_workshop.py`：删 `_REFERENCE_INDICES`/`_reference_index`/`_relative_metric_score`/
      `_metric_number`；`_metric_evidence` 重写（同组分数+原始指标+AAS 对齐精度标签）；
      「排序与筛选」弹层加比较场景单选（QSettings 持久化）；详情/技术说明/无障碍文本全链路接场景；
      技术说明新增「评分依据（同组相对分）」区（组/口径/来源/URL/核实日期/外部参照）
- [x] `model_evaluation_metadata.py`：Paraformer 卡片 v2.0.4 现值+RTF、SenseVoice 论文 Table6/7、
      whisper-turbo OpenASR 行、qwen_local 中文集行、funasr_nano Qwen 复测行（双来源不合并）、
      四处假指数文案改基准事实、EN 路径 dataset 翻译映射补全
- [x] 测试：新 `tests/test_model_benchmark_scoring.py` 22 项；更新 test_model_detail_technical_ui /
      test_p17 / test_round37 / test_progressive_disclosure_ui 四个存量断言
- [x] offscreen UI 验证（脚本 `tmp/workshop-bench-20260918/verify_ui.py`，截图同目录）：
      页面打开 773ms（含首轮渲染）、场景切换五档正常、搜索不改分数、6 次整页 grab 37ms；
      卡片（zh 场景 FireRed 97 / FireRed-LLM 100 / Qwen 88 / 速度全"待测"）、详情
      （"同组相对评分 · 中文通用识别"标题）、技术说明（评分依据区+来源链接）经视觉核验无布局破损
- [x] PROJECT_STATE.md 更新

## 测试证据（2026-09-18）

- 新增 `tests/test_model_benchmark_scoring.py`：**22 passed**（同组最佳=100 / 单调性 / sqrt 数值 /
  RTFx 方向 / 整数同分保未取整 / 外部参照定最佳 / 零值与非法值 / 单来源组不上卡 / 主组唯一 /
  场景切换 / AAS 不混 CER / API 无数据不编分 / 纯函数离线稳定）。
- 工坊相关批次（benchmark_scoring + model_detail_technical_ui + p17 + round37 + model_workshop +
  round32 + round18）：**106 passed**；progressive_disclosure：**17 passed**；工坊消费方宽批次
  （download_sources/gui_perf/home/p0_live/offline_dep/p18/p3/p63/p8a/round33/round34/round38/
  ui_design/ui_motion）：133 passed / 4 failed——其中 3 个为本轮文案断言已修复（上述 17 passed 覆盖），
  **`test_round38_diarization_speakers.py::test_alternate_primary_segments_carry_speaker_and_resolver_seam`
  为 HEAD cd9afee 既有失败**（干净 worktree 复现，`moss_firered_pipeline.py:3107
  best_alternate_window` 返回空元组），归属术语库轮工作区提交，不在本轮范围。

## Findings / Blockers

- 无阻塞。价格类数字（DashScope/Scribe/OpenAI）官网多为 JS 页面，未逐项核出，标"以官方价格页为准"。
- 本轮未实测任何 GPU/收费 API 速度（用户边界）；所有本机速度显示"待本机实测"。
- round38 既有失败见上，建议在术语库轮收口时修复。


## Decisions

- 单模型组（组内只有本模型、无外部参照）不显示分数——避免"仅有一行数据也拿 100"的误导。
- 外部系统（同表 API/闭源模型）计入组内最佳（best 取全表），保证"100=同表最佳"语义成立；
  未注册模型只在技术说明里作参考行。
- 官方 RTF（H100/V100/A100/未声明硬件各异）不构成速度组，仅作参考行；唯一同协议速度组是
  HF OpenASR RTFx（英语场景）。
- 场景固定五种：中文通用 / 中文长音频·多人 / 中文方言 / 英语 / 字幕时间轴·对齐；默认中文通用。
- 卡片评分每（场景×指标）只取一个主组（card_score）：FireRed 表与 Qwen 表的两组同场景数字
  绝不并排出现在卡片上；非主组数据以"另有同表数据 …见技术说明"提示，技术说明里全量展示。
- groq_api 与 whisper 共用 large-v3-turbo checkpoint：准确度（OpenASR Mean WER 7.83%）随模型
  转移并标注"托管侧未实测"；速度不互推。
- WhisperX 默认对齐模型不含中文（Qwen 官方表中文列无数值佐证）→ 不作为中文字级对齐候选。

---

# 追记 · 2026-09-18 V+ 产品方向纠正：参考指数三层结构

## 用户纠正（本轮目标）

上一轮"只有主基准组能上卡 + 无本机测试不显示速度 + API 无同组成绩不给分"过度限制，
大量卡片变"—/待测"影响实际使用。纠正为：**严格管理原始证据，灵活生成产品参考分**。

## 三层结构（复用现有代码，未大规模重构）

1. 原始评测记录：`GROUPS` + profiles（保留，只存可核实事实）。
2. 严格同组比较：sqrt 引擎（保留，技术说明展示）。
3. **2ByteASR 参考指数（新，卡片默认显示）**：`_REFERENCE_INDEX`（ref-v2-2026-09-18）——
   direct 公开换算 / calibrated 跨表校准 / tier 5 分粒度档位 / same_family 同系换算 /
   official 官方环境参考；估算分显示"约 N"；每条带 label/reason/detail/sources。

## 重新检索纠正（2026-09-18）

- **Artificial Analysis 非流式榜单（AA-WER v2）**：英语 ~8h（AgentTalk 50%+VoxPopuli 25%+
  Earnings22 25%，whisper 归一化）；Speed Factor=音频时长/API 响应耗时（含网络，7 天中位）。
  第一手实测覆盖我们的 API 卡：**MAI-Transcribe-2 WER 2.0%（榜内最佳）/SF 323.6**、
  **Groq turbo 4.6%/170.9**、**GPT Transcribe 3.3%/40.8**（gpt-4o 4.0/36.3、mini 4.5/43.1）。
  上轮"API 全家族无公开同协议数据"结论错误，予以纠正。
- **跨榜校准锚**：whisper-large-v3-turbo 双榜同模型——OpenASR Mean WER 7.83 vs AA 4.6
  （比值 1.70）、RTFx 200.19 vs SF 170.9（比值 1.17）。英语参考分统一到 AA 尺度
  （MAI 2.0 为榜内最佳定 100 参照），OpenASR 三家经锚换算：canary 78 / glm 70 / turbo 66。
- 速度统一尺度：canary RTFx 418=100（本参考目录公开速度最佳）。

## 覆盖结果（19 个注册模型）

- 中文准确度 16/19 有分：直接换算 3（FireRed-LLM 100/AED 97/Qwen3 88）+ 估算 13；
  canary 明确"不支持中文"；omni_asr 准确度真未知（无逐语言公开成绩）；qwen_aligner 走对齐精度 100。
- 速度 18/19 有公开参考分（qwen_aligner 无公开对齐速度=具体缺口；custom 按配置型号匹配）。
- API 卡全部有分（未配置密钥不影响）；型号切换/别名/未收录型号均有透明标注。

## 估算分推导速查（全部在 _REFERENCE_INDEX detail 字段）

| 模型 | 分 | 一句话推导 |
|---|---|---|
| moss zh | 约80 | AISHELL-4 同表最佳（胜 Doubao/Gemini3/ElevenLabs），长音频多人口径不与朗读集直比 |
| funasr_nano zh | 约78 | Qwen 表 WS net 6.35 经 Qwen3 锚 88 校准：88×sqrt(4.97/6.35) |
| sensevoice zh | 约75 | 论文同表全胜 Whisper-L-v3，跨集区间 63-95 取档 |
| paraformer zh | 约70 | AISHELL-1 1.95/WS 6.97 对照 FireRed 0.57/4.53，区间 52-78 取中低 |
| whisper zh | 约60 | large-v3 经 Qwen 表换算约 62 × turbo 轻微退化 |
| glm zh | 约75 | 官方自述均错最低；中文成绩图为图片无文本数值（中文证据有限） |
| qwen 系 API zh | 约85 | 托管 flash 未单独公布，按本地 1.7B 官方 88 同系取档 |
| groq zh | 约60 | turbo checkpoint 模型级转移（托管路由未验证） |
| mai zh | 约75 | AA 英语榜最佳 2.0% + 多语言声明；中文未验证（通用参考） |
| openai zh | 约65 | GPT-4o-Transcribe 中文集两极（Fleurs-zh 2.44 优/WS 15.30·32.27 差） |
| 速度估算 | 各 | RTFx 折算/官方 RTF 跨硬件/SF 实测/服务档位，detail 逐条说明 |

## 修正的上轮错误/遗漏

1. AA 榜单存在且覆盖 MAI/Groq/OpenAI——"API 无公开数据"结论错误。
2. WhisperX 中文无数值佐证保留，但不再作为"API 全不给分"的理由。
3. SenseVoice/Paraformer/Fun-Nano/MOSS 上轮因"非主组"全部无分——本轮全部恢复。
4. 速度"待本机实测"整列——改为公开参考分默认+本机实测可选。

## 测试

新增 `tests/test_model_reference_index.py` 20 项 + 更新 2 处存量断言；
工坊批次 162 通过；round38 既有失败 stash 复核仍为 HEAD 存量（术语库轮工作区）。

## UI 验证（tmp/workshop-bench-20260918/v2_*.png）

中文场景本地卡全部有分（约80/97/100/88/约78/约75/约70/约60）；API 页签 MAI 约75/95、
Qwen 约85/约40（未配置密钥）；详情标题"2ByteASR 参考指数 · 中文通用识别"；
技术说明三层区块齐全；五场景切换/6 次整页 grab 47ms 无卡顿。
