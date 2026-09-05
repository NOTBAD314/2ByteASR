# 2026-09-05 四十二轮：Studio 识别五项（方案弹窗/词库状态/后台运行/API 卡死/MAI 404）

## Goal

用户五项反馈（截图+本机日志实录）：

1. **P1** Studio「识别字幕」弹窗无法自主选择 API 识别、方案选项太少——把主页的模型选择弹窗
   （ModelPickerPanel，含在线 API 卡+配置）作为二级弹窗接入；识别方案下拉与主页 `plan_options()`
   对齐（补 省显存/仅转写/API 转写）。
2. **P2** 识别词库勾选后摘要仍显示「未选择词库」。
3. **P3** 点击识别后应转后台运行，左侧字幕列表显示运行状态（阶段+耗时+取消），用户可边看视频边等。
4. **P4** 在线 API 识别会「一直卡住」。
5. **P5** MAI 测试连接失败（404）。

## 根因（已实证）

- **P5**：`llm_config.models_url()` 只识别 `/v1`、`/openai` 挂载点；openrouter_word 预设地址是
  完整转写端点 `https://openrouter.ai/api/v1/audio/transcriptions` → 探测 URL 拼成
  `…/audio/transcriptions/v1/models` → 404（用户截图实证，URL 逐字符吻合）。
  转写本身没问题（12:04 日志 OpenRouter·字级 MAI 55s 成功）。
- **P2**：`studio_media_flow.py` 词库 item flags = `ItemIsUserCheckable|ItemIsEnabled`
  **缺 ItemIsSelectable** → QComboBox 无法把 currentIndex 移到该项 → `activated` 永不发射
  （offscreen 探针实证：click 后 dataChanged+勾选生效但 activated=[]）→ 摘要永不刷新。
  修复形态探针验证：加 ItemIsSelectable 后 activated 正常发射且视图不再自动勾选
  （不会双重翻转），保留手动翻转+同步即可。仓库其余可勾选下拉都是 `flags | UserCheckable`
  （保留 selectable），只有此处整体替换 flags。
- **P4**：`_handle_studio_recognition_request` 用 `QTimer.singleShot(0, _start_run)`，而
  `_start_run` 多个早退分支弹 `QMessageBox`（如 API 缺 Key 时 `persist_asr_configuration`
  require_ready 抛错 → "识别后端未保存"警告框）。弹窗盖在 Studio 弹窗（ModalHost overlay）之下
  用户看不见 → 嵌套模态事件循环吞掉所有输入，弹窗计时器仍在走「准备模型 · mm:ss」=「一直卡住」。
  且早退后无人调用 `fail_recognition_runtime`，start 按钮永久禁用。
  （15:00 的 filetrans ParseError 失败发生在旧 EXE（15:13 才换入 4cf24ee），四十一轮修复已在位，
  15:17 API run 成功——无真实管线挂死。）
- **P1**：Studio 弹窗方案下拉硬编码 4 项（quality/speed/home/custom），无 API 转写；高级配置三个
  QComboBox 复制主页选项但无法打开模型选择弹窗（API 服务商/配置/下载都做不了）。
- **P3**：Studio 识别全程弹窗模态阻塞（`_start_run` 有 studio context 时不切进度页，
  事件只路由回弹窗 label）。

## Non-goals

- 不动管线写回/缓存签名（本轮无管线逻辑改动）。
- 不改 MOSS 速度（15:30 实录 19 块 2 worker 6 分钟属正常范围，用户可切 API/速度方案）。
- 不做运行中重开识别弹窗编辑（重入守卫已有，提示"已有任务在进行中"即可）。

## Acceptance criteria

1. `models_url`：完整端点后缀（`/audio/transcriptions`、`/transcriptions`、`/transcription`、
   `/chat/completions`、`/responses`、`/embeddings`）先剥离再判挂载点；openrouter/groq/openai/
   dashscope 用例单测全绿。
2. Studio 词库下拉：真实点击（QTest）勾选/取消勾选后摘要立即正确（offscreen 回归锁定）。
3. Studio 弹窗：方案下拉含主页全部方案（质量/速度/省显存/仅转写/API转写/自定义/当前主页方案）；
   高级配置每行可打开主页同款模型选择弹窗（二级，关闭后回到识别弹窗并刷新选择）。
4. 点击开始后：识别弹窗关闭、左侧字幕列表出现状态芯片（阶段+mm:ss+取消按钮），
   视频可正常播放（不阻塞）；识别完成/失败/取消芯片均有终态文案。
5. API 识别启动失败（如缺 Key）：警告框可见（弹窗已先关），芯片显示失败原因，可重新发起。
6. 完成语义：识别期间用户有编辑（autosave 代次变化）时提供「重新加载/保留编辑」选择；
   保留编辑=内存中正式字幕被识别结果替换（基线 cue 移除+final delta 应用），无编辑则静默重载（现行为）。

## Current state

- **全部完成**（T1-T9）。测试：新增 `tests/test_round42_studio_recognition.py` 15 项全绿
  （含真 MainWindow 构建）；更新 test_p68 plan 数量断言；相关回归
  （recognition_plans/p5_llm_pipeline/p74_provider/ui_ia/studio_ui/ui_polish/recognition_history/
  p8c_provider_profiles/p9a_r5）除 HEAD 存量外全绿（p68 六项与 test_studio_ui
  style_scope 一项均 stash 复现=存量）。headed 冒烟 `scripts/verify_round42_studio_recognition_headed.py`
  **8/8 PASS**（真窗口：方案全量/API 应用/词库真实点击/二级选择弹窗开+关恢复/后台芯片
  运行+失败态），截图 tmp/shots-round42/ 八张，视觉检查无重叠截断。
- 待用户真机验证；**EXE 已重建入位 dist（a485a93，1380MB/15689 文件，staging 154s+
  120s 冷启动冒烟+swap 后 18s 复验+identity Dirty=False）**。注：无工程状态下
  WM_CLOSE 不退出与旧 dist 一致（frameless 存量行为，非本轮回归）。

## Tasks

- [x] T1 探针实证 P2 根因与修复形态
- [x] T2 P5 models_url 端点后缀剥离 + 单测
- [x] T3 P2 词库 flags 修复
- [x] T4 P1 方案下拉 plan_options + 二级 ModelPickerPanel（_open_model_picker 加 on_closed）
- [x] T5 P3 后台化：dispatch 关弹窗 + cue list 状态芯片 + 取消信号 + 事件路由改造
- [x] T6 P4 _start_run 同步调用 + _run_block_reason 捕获 + 失败落芯片
- [x] T7 完成语义：autosave 代次对比 + 保留编辑分支（final delta 基线替换）
- [x] T8 测试（models_url + Studio 弹窗 offscreen 回归）
- [x] T9 headed 冒烟 + PROJECT_STATE + 架构文档 + 提交

## Findings

- QComboBox 可勾选下拉铁律：**flags 必须保留 ItemIsSelectable**（整体替换 flags 会吞掉它）——
  无 selectable：视图 delegate 自动勾选但 activated 永不发射；有 selectable：activated 正常
  发射且 delegate 不自动勾选（手动翻转不会双重）。两者互斥，写错一边就是"勾了但摘要不动"。
- ModalHost 单内容交换：二级弹窗=show_content 换内容 + retain_content=True 保住一级 +
  on_closed 回调恢复一级。
- `_start_run` 的早退分支全部 QMessageBox 化——任何宿主 overlay 存在时都会变"隐形模态卡死"；
  `_run_block_reason` 让调用方能拿到失败原因落芯片。
- 15:00 ParseError 失败在旧 EXE（dist EXE 15:13 换入 4cf24ee），非四十一轮修复失效。

## Decisions

- Studio 识别完成后：autosave 代次（`_autosave_generation`）对比判断识别期间是否有编辑；
  有编辑→ QMessageBox 二选（重新加载/保留编辑），无编辑→静默 reload（保持现行为）。
- 保留编辑分支的内存替换：dispatch(start_final) 记录基线 cue id 集合，
  `apply_recognition_cue_delta(state=final)` 时同时移除基线 id（final/replace 语义），
  用户在识别期间新建的 cue（不在基线集）保留。
- 词库修复采用 activated+手动翻转（探针实证此形态下视图不会自动勾选，无双翻风险）。

## Blockers

（无）

## Progress

- T1-T9 全部完成。15+42+34+16 测试绿（存量失败 stash 复现确认与本轮无关）；
  headed 8/8；架构文档 studio.md/recognition.md 不变量落盘；
  Studio 失败/取消也弹任务通知（后台化收尾）。
