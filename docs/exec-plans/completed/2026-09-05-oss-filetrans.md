# 2026-09-05 · 第四十轮：OSS 臨時音頻中轉 + Qwen Filetrans Provider（附转写风格可见性/下拉置顶）

## Goal

1. **转写风格可见性**（用户实录："下拉的两个选项在哪呢？"）：转写风格下拉（R39）只存在于
   设置页 ASR 面板；用户从模型工坊 → MAI 卡片「配置」打开的是 **API 服务配置弹窗**
   （`_open_api_key_dialog`），里面没有该选项 → 把转写风格下拉加进该弹窗（与设置面板同源同步）。
2. **下拉选中项置顶**："目前选择的模型 点开后就应该是在第一行第一个 而不是固定位置得一直往下滑来找模型"
   → `FramelessPopupCombo` 增加选中项置顶能力（showPopup 前把当前项移到第 0 行），
   应用于 API 服务下拉（设置面板+弹窗）与主力转写模型下拉。
3. **OSS 临时音频中转层 + Qwen-Audio-3.0-ASR-Flash-Filetrans Provider**（用户完整规格）：
   本地媒体 → 准备 ASR 音频 → 上传 OSS → V4 预签名 HTTPS GET URL → 提交 Qwen 异步
   filetrans → 轮询任务 → 解析转写 → 删除临时对象。全程自动，不要求用户手动上传/复制 URL。

## 用户 OSS 参数（图二）

- Region `cn-hangzhou`，Endpoint `https://oss-cn-hangzhou.aliyuncs.com`，Bucket `2byte`，
  前缀 `asr-temp/`，TTL 86400s，自动删除=true（均作为设置 UI 预填默认值）。
- AccessKey ID/Secret 不在截图里（账号级凭据）→ 由用户在设置 UI 填入，DPAPI 保存。
- Bucket 当前公共读；设计必须走 **私有 + V4 预签名**，不依赖公共读 ACL。

## 硬性约束（用户原话要点）

- key 规则 `asr-temp/{YYYYMMDD}/{uuid}.{ext}`——不得把本地文件名当对象标识（防碰撞/防泄漏）。
- **不得把 OSS AccessKey ID/Secret 传给 Qwen**——Qwen 只收 presigned HTTPS URL。
- OSS Secret 与 DashScope Key 一样 DPAPI 加密；不得明文进 config/log/exception/telemetry。
- RAM 子账号最小权限（PutObject/GetObject/DeleteObject）即可用。
- Qwen filetrans 是异步任务：submit 返回 ≠ 识别完成；必须轮询到终态。
- try/finally 清理临时对象（成功/失败/取消都删）；启动/每日清理 `asr-temp/` 下 >48h 对象。
- 上传进度与识别进度分开汇报；生命周期 PREPARING_AUDIO/UPLOADING/SUBMITTING/PENDING/
  RUNNING/DOWNLOADING_RESULT/PARSING/CLEANING_UP/COMPLETED/FAILED。
- 日志允许：bucket/region/object_key/上传耗时/对象大小/task_id；
  **禁止**：AccessKey Secret、完整预签名 query、DashScope Key；
  预签名 URL 只能记 `https://2byte.oss-cn-hangzhou.aliyuncs.com/asr-temp/.../<uuid>.wav?[REDACTED]`。
- 提交前对 URL 做最小可达性验证（HEAD/GET 预签名 URL 一次）。
- 测试连接 = 真实上传→预签名 GET→HTTP GET 验证→删除；成功显示 `OSS 已连接 · cn-hangzhou · 2byte`。
- 不影响既有 MAI/OpenRouter/本地 provider；复用现有 Provider/DPAPI/lifecycle/cancel/logging 架构。

## Non-goals

- 不改 bucket ACL / 不建 CDN / 不做断点续传。
- 不做说话人身份推断（filetrans 无 diarization；继续遵守 R38 的"file-local speaker 无永久身份"）。
- 不把 OSS 凭据写入 settings JSON（settings 只存非密钥字段）。

## Acceptance criteria

1. API 服务配置弹窗内有「转写风格」下拉，保存链生效（与设置面板同步）。
2. API 服务/主力转写模型下拉打开时，当前选中项位于第一行。
3. `TemporaryAudioStorage` 抽象 + OSS 实现（upload/create_download_url/delete/test_connection/
   cleanup_stale_objects）；对象 key 按 uuid 规则；V4 预签名。
4. 新 preset `qwen_filetrans`（协议 `dashscope_filetrans`，模型 `qwen-audio-3.0-asr-flash-filetrans`），
   提交+轮询+解析 sentences/words（ms→绝对秒），try/finally 删除对象，取消感知。
5. 设置 UI：OSS 区块（预填默认值）+ DPAPI 凭据字段 + 测试 OSS 连接（真实 e2e）。
6. 测试覆盖用户 10 场景（CI 用 fake storage；真实 OSS 走测试按钮）。
7. 日志脱敏：签名 query 与密钥不出现。
8. 回归：既有测试不退化；EXE 重建入位 dist。

## Current state

- 调研完成：oss2 2.19.1 已在 .venv-main（AuthV4 可用）；DPAPI 通用 payload 可挂
  OSS_ACCESS_KEY_ID/OSS_ACCESS_KEY_SECRET；`_open_api_key_dialog`（ui.py:6737）为弹窗落点；
  `FramelessPopupCombo.showPopup`（main_ui_popup.py:269）为置顶落点；filetrans 接入点
  `transcribe_qwen_reference` backend=="api" 分支（asr.py:1802）。

## Tasks / Findings / Decisions / Progress

### Findings

- **图一诊断**：用户找转写风格的位置=模型工坊→MAI 卡「配置」→`_open_api_key_dialog`（ui.py），
  该弹窗此前只有 服务/模型/地址/密钥 四行——转写风格在设置页 ASR 面板（asr_panel 隐藏不渲染）。
- **filetrans 官方契约**（help.aliyun.com/zh/model-studio/fun-asr-recorded-speech-recognition-http-api
  + non-realtime 用户指南，四十轮核实）：提交 `POST /api/v1/services/audio/asr/transcription`
  （header 三件套含 `X-DashScope-Async: enable`，漏掉则无法异步）；body `input.file_urls[]`（公网
  URL，不支持 base64/本地）+`parameters`（HTTP API 文档列 vocabulary/channel_id/diarization_enabled/
  speaker_count/language_hints；**enable_words 出现在用户指南**——控制句级(false 默认)|词级(true)
  时间戳；qwen-audio-3.0 版独有即时热词 vocabulary）；轮询 `GET /api/v1/tasks/{task_id}`
  （task_status PENDING/RUNNING/SUCCEEDED/FAILED…，**任一子任务成功整体即 SUCCEEDED，必须查
  subtask_status**）；结果 transcription_url（24h 有效）→`transcripts[].sentences[]{text,
  begin_time,end_time(ms),speaker_id?,words[]{text,punctuation,begin_time,end_time(ms)}}`；
  **diarization_enabled 适用 qwen-audio-3.0-asr-flash-filetrans**（R39 笔记以为只有 fun-asr，
  本轮核实 Qwen-Audio 也在支持列表）→ 词级时间戳+说话人分离都能拿到。
- enable_words 不在 HTTP API 参数表 → 提交体三级 400 降级（context+全参数 → 无 context → 裸 body）
  兜底；解析端 words 缺失时自然退化为句级时间戳行。
- **V4 预签名 URL 的 query 必然含 key-id（x-oss-credential）与派生签名**——"不把 OSS 凭据传给
  Qwen"的可执行口径=请求体/头绝不出现凭据字段，Qwen 只收 URL 本身；Secret 永不出现（签名≠Secret）。
  测试按此口径断言。
- oss2 2.19.1 已在 .venv-main（AuthV4/Bucket(region=)/sign_url/put_object(progress_callback)/
  ObjectIterator 全可用）；DPAPI 通用 payload 直接挂 OSS_ACCESS_KEY_ID/SECRET，read_secret_value
  自带 env 回退（CI 可注入）。
- asr_panel（设置页）本就 hidden 不渲染——ASR 配置的真正 UI=配置弹窗+模型工坊，OSS 区块进弹窗
  （filetrans 选中才显示），不另建设置页。

### Decisions

- filetrans **不做本地 VAD 切块**：服务端自带 VAD；整段上传（与三十六轮 10s 短块语义不同）→
  主力缓存签名 bump `vad_10s_v3` + `api_protocol`，防旧缓存复活/跨协议串缓存。
- 解析复用 `_api_transcription_rows`：filetrans 结果转 verbose_json 同构 dict（ms→s，sentence
  speaker_id→segment.speaker），说话人继承/强制分行/越界丢弃/钳制全部继承三十八轮语义，不写平行解析器。
- 取消路径：每轮 poll 前 `_raise_if_queue_cancelled`；CancelledError 时先尽力 `POST /tasks/{id}/cancel`
  再 raise；finally 删对象（oss_auto_delete=false 时保留并提示 48h 兜底清理）。
- 日常清理走 marker 文件（secrets.dat 同目录 oss_cleanup_marker.txt 记日期），不写 settings——
  后台线程写 settings 有竞态；启动 20s 后守护线程执行，全 best-effort。
- OSS 区块用 QGroupBox（视觉评审：两套 QFormLayout 阶梯错位）+非 filetrans 时 adjustSize 收缩。

### Progress

1. ✅ 转写风格下拉进配置弹窗（同源回写设置面板）+selectedFirst 置顶
   （FramelessPopupCombo.showPopup 前移动当前项到第 0 行；API 服务两处+主力模型）。
2. ✅ `twobyteasr/temp_audio_storage.py`：TemporaryAudioStorage Protocol/StoredObject/
   StorageTestResult/OssTemporaryStorage（uuid key/V4 预签名/真实连通测试/>48h 清理）/
   oss_storage_from_settings/maybe_cleanup_stale_objects/redact_signed_url。
3. ✅ llm_config：read_oss_credentials/save_oss_credentials（DPAPI+env 回退）+协议白名单
   +dashscope_filetrans（settings/ui/validate 三处同步）。
4. ✅ asr.py：`_transcribe_qwen_filetrans` 生命周期驱动 + submit/poll/cancel/download/parse 五件
   +transcribe_qwen_reference 的 api 分支在 VAD 切块前拦截 filetrans。
5. ✅ ui.py：preset qwen_filetrans + 弹窗 OSS 分组框（预填默认值+占位+测试 OSS 连接 QThread）
   +`_persist_oss_fields`（configure_runtime_asr 带 oss 键）+启动 20s 后台清理钩子。
6. ✅ model_workshop：qwen_audio_filetrans 卡（api_preset/场景/指数/顺序）；requirements-main
   +oss2==2.19.1；spec hiddenimports +oss2/oss2.defaults/crcmod。
7. ✅ 测试 13 个（用户 10 场景+UI 弹窗+selectedFirst+settings/DPAPI roundtrip）全绿；
   回归 91 绿（round32-39 API 链+workshop+settings）。
8. ✅ agy 视觉评审：初评 86/100（地址截断/阶梯错位/空白/占位四扣分项）→ 修复后复审
   10/9.8/10/10/9.8（tmp/review/round40-agy*.txt）。
9. ✅ 文档/commit/EXE 重建+swap/memory：六块 commit（storage/recognition/ui/test/docs/fix-ui）；
   staging 019472e（Dirty=False、1345.9MB/15686 文件、oss2 随包 PYZ 24 模块+C 扩展）→120s 冒烟
   SMOKE_OK→swap→18s 复验 REVERIFY_OK。

## Acceptance 核对

1. ✅ 弹窗有「转写风格」，保存链生效（test_api_key_dialog_has_style_combo_and_selected_first）。
2. ✅ 选中项第一行（popup 测试+截图 round40_popup_selected_first.png+agy 10/10）。
3. ✅ 抽象+OSS 实现+uuid key+V4 预签名（test_same_named_local_files…/storage 测试）。
4. ✅ preset/协议/提交轮询解析/取消清理（happy/failure/cancel 三路径测试）。
5. ✅ 设置 UI：OSS 分组+DPAPI+测试按钮（filetrans 选中显示；agy 复审通过）。
6. ✅ 10 场景（见 tests/test_round40_oss_filetrans.py docstring 映射）。
7. ✅ 日志脱敏（capsys 断言 ?[REDACTED] 且 Secret/Key 不出现）。
8. ✅ EXE 重建入位 dist（019472e，冒烟+swap+复验全过）。

**结论：全部完成（2026-09-05）。待用户真机验证：配置弹窗转写风格可见/下拉置顶/
选 Qwen 录音文件识别→填 OSS AccessKey→测试 OSS 连接→真实素材跑一轮 filetrans。**
