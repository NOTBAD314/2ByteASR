# 2026-09-04 三十三轮：API 模型使用链路九项（key 弹窗/分存/显示、工坊反馈、API转写方案、连接测试）

## Goal

三十二轮新增 API 接口的实测反馈九项全闭环（用户五截图 + agy 读图实证）。

## 用户反馈与图证

1. **key 弹窗流程**：首次点"使用"弹 key 窗（正常）；保存后再点"使用"又弹窗且
   卡片按钮显示"取消使用"，关掉才正常（图 A=角色 picker，当前: MAI-Transcribe-2）。
   期望：已保存 key 后再点"使用"不再弹窗，直接生效。
2. **点"使用"后词库自动选上"洛克王国世界"**（图 A 左面板"洛克王国: 世界 ×"+
   底部"识别方案与 1 个词库已就绪"）——查根因。
3. **MAI 是微软的**，图标不应是 OpenAI 花 logo（图 B：与 OpenAI 卡同图标）。
4. **工坊点"使用"没反应**：不弹 key 窗、不显示"正在使用"（backend 实际已切到
   api——图 B 左侧"主力转写：在线 ASR API 已安装"）。期望每次点都有明确反馈。
5. **识别方案加「API转写」预设**：API 接管主力转写+字幕时间轴。
6. **在线 API 页显示当前使用的 API 模型**（如 MAI 的）。
7. **转写时 API 401 报错**（图 A 日志：`ASR API(mai-transcribe-2)` HTTP 401
   Unauthorized ×7 轮重试）→ 选模型时能**测试连接**确认 key/模型。
8. **模型 ID**：OpenRouter 完整 id=`microsoft/mai-transcribe-2`（用户权威给出）。
9. **key 存储**：图 B 显示"已配置: Windows DPAPI / **QWEN_ASR_API_KEY**"——
   全局单 key scope（qwen_asr）被所有服务商共用：切 OpenRouter 仍带 DashScope
   旧 key=401 根因。期望：按服务商分存；填一次后一直显示（masked 后四位）+
   显示/隐藏切换，明确"有没有写入、走的哪路"。

## Non-goals

- 不改 DPAPI 加密机制本体；不动本地模型链路。
- 日志文案"Qwen API 短块失败"统一为按 provider 显示（顺手，若改动小）。

## Acceptance criteria（全部达成 ✅）

- [x] **根因（读写不对称）**：key 保存一直按 `save_api_key_for(provider)` 分存，
      但读取（运行时 endpoint/工坊状态×3/弹窗占位符/主页摘要）全走
      `resolve_api_key("qwen_asr")` 的 legacy 桶（QWEN_ASR_API_KEY）——切
      OpenRouter 运行时带着旧 DashScope key（HTTP 401）+工坊状态永远
      "configure"（重复弹窗）。修=新 `read_asr_api_key(provider, url)` 统一
      五处读取；dashscope 保留 legacy 回填，其余不回退防串 key（用户此前
      填过的 OpenRouter key 已在 scoped 桶，无需重填）。
- [x] 已存 key 后点"使用"不再弹窗：`_apply_asr_api_preset` 检查 scoped key，
      有则直接保存应用+刷新工坊+状态行"已使用 xx"；保存链路统一刷工坊
      （`_refresh_workshop_after_asr_change`）。
- [x] key 弹窗重做：打开即预填已保存 key（Password 掩码+「显示/隐藏」切换+
      切换服务商联动刷新）；占位符带 masked 后四位；**「测试连接」按钮**
      （/v1/models 验证 key+地址；DashScope 提示不支持列表接口）。
- [x] MAI 图标：fa5b.microsoft+实心蓝底（monogram 对无 logo 卡补
      icon_background——该字段此前从未被消费）；默认模型 id=
      microsoft/mai-transcribe-2（openrouter+azure 预设）。
- [x] 「API转写」识别方案（primary=api/review=api/timeline=off=API 块边界
      接管时间轴；matching_plan 反推）。
- [x] 当前 API 可见：api tab 副标题"当前使用：服务商 · 完整模型 id"；
      工坊组合卡/主页角色卡短形态"OpenRouter · mai-transcribe-2"（组合卡
      标签允许两行折行）；_model_state 的 api 视角看主力∪复核（详情面板
      选中态与浏览一致——此前 role="api" 只查复核后端永不 selected）。
- [x] 词库定性（Findings）：主页全局词库记忆/游戏名自动绑定持久化显示，
      与模型使用无关；实际识别 run `enabled_glossary_ids=[]`（不带词库），
      Studio 识别对话框默认不选（三十一轮已改）。主页 chips 显示与实际
      生效的差异记为已知项。
- [x] 测试：round33 守护 6 项（scoped 读取断言/卡片按 provider 判配置/
      api 方案/品牌/短标签/persist 沿用 scoped key）+回归 103 绿+headed 5/5
      +agy 三轮 6.5→7.7→**9.5/10**。

## Findings

- agy 读图（tmp/review/round33-user/agy-read-1/2.txt）：key 弹窗形态、401 日志
  逐字取证（`ASR API(mai-transcribe-2) HTTP 401 ×7`）；key 行显示
  QWEN_ASR_API_KEY 实证。
- `_model_state` 对 role="api" 读复核后端——详情面板永不显示选中态（agy
  复审抓出）；已改为看主力∪复核。
- `icon_background` 字段对无 logo_asset 的卡从未被任何样式消费（QSS
  monogram 透明）——白线框图标在深色主题发空。
- 组合卡窄列（~200px）放不下"服务商全名 · 完整 id"：presets 新增 `short`
  字段（OpenRouter/Azure/Qwen-Audio…）+模型 id 取尾段+两行折行。
- 工坊工具栏按钮文案截断（"智能断"/"任务设"）为存量，未动。

## Progress

- 2026-09-04 全部完成：源码 5 文件+测试+headed+agy 9.5/10。
- 2026-09-05 EXE 重建入位 dist：staging 增量 121s（identity=39e6682 Dirty=False、
  386 源文件、1343.0MB/15637 文件）→ 120s 冒烟（缓存 713.3MB 稳定+干净退出）→
  frozen identity 复核 → swap → 18s 复验全过。

## 三十四轮追加（2026-09-05，用户四项反馈）

- **工坊点"使用/取消使用"依旧无反应**：根因=API tab（browser_role="api"）点击
  链落进 `_selection_target`/`_selected_model_key_for_role` 的三角色字典
  KeyErrors，被 Qt 吞掉=零反馈。修=api 浏览视角的操作映射到主力角色
  （_perform_action/_selection_target/_selected_model_key_for_role 三处）；
  取消使用=primary→none。
- **配置后无法再次修改 key**：API 卡新增「配置」按钮+详情面板「配置密钥与接口」
  按钮（本地卡隐藏）→ `api_configure_requested` 信号 → ui
  `_open_api_key_dialog_for_preset`（总是弹窗，与"使用"的有 key 不弹互补）。
- **转写日志名称**：`使用 ASR API（model）`/`[完成] Qwen ASR API：x/y` 改按
  `asr_api_display(endpoint)`（服务商·模型，如 OpenRouter · microsoft/mai-transcribe-2）。
- **整轮失败"最终字幕超过硬性长度/时长上限"**（任务报告实证：2字/5.05s 等
  6 条，output.py validate_final_cues raise）：短字幕（≤16 字）继承长段时间
  （断句产物）→ 改为**截断到 MAX_SUBTITLE_SECONDS=5s+告警**；字数超限与空段
  保持硬失败。坑：截断阈值不能带 +0.05 容差（5.0501s 边界漏网，浮点
  5.05>5.05 为 False）。
- 测试：round34 守护 4 项（api 点击不 KeyError+emit 断言/配置按钮显隐/
  截断护栏+字数仍硬失败/display）+回归 44 绿+R32/R33 headed 复跑全过。

## Progress

- 2026-09-04 计划建立；agy 读图完成（tmp/review/round33-user/agy-read-1/2.txt）。

## Blockers

- 无。
