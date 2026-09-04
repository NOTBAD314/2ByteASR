# 2026-09-04 剪辑助手召回质量与可用性轮（第二十九轮）

## Goal

用户六项反馈全部闭环：剪辑候选的判断依据从"弹幕多寡"升级为
**弹幕信号聚类 + 字幕语义双路召回 + 内容级证据**；支持 30 分钟以上长片段；消除同一片段
重复出现；"为什么值得剪"用直白证据呈现；分析完成自动收起设置；分析模型可选。

## Non-goals

- 不改 Recognition schema / `.2byteasr` 工程格式 / settings 持久化 schema（模型选择为
  QSettings UI 偏好 + 调用点覆写，不写 runtime settings）。
- 不动 Livestream Skill 发现机制（HighlightSkillAdapter 保持现状）。
- 不做音频/响度信号（系统提示词明确禁止，且无音频分析基建）。

## Acceptance criteria（全部达成 ✅）

- [x] 有弹幕时，无弹幕峰但字幕语义强的"安静精彩段"也能出现在候选中
      （`test_quiet_highlight_recalled_with_danmaku_bound`）。
- [x] 连续高能弹幕窗口聚成**一个**候选，span 覆盖整段（合成 25 分钟弧 =
      1 个候选 1596s，headed 实证）；相邻重复候选 gap-merge；独立事件不误合并
      （`test_gap_merge_nms_merges_fragments_not_events` + 存量 NMS 测试保持绿）。
- [x] 建议长度上限提升到 3600 秒，min/max spinbox 联动不矛盾。
- [x] 候选卡默认可见证据行（观众在笑/在惊叹/在说 + 台词引用去重）；local reason 由
      真实证据构成（"弹幕高峰 N 段共 X 条，最热时约为平时的 Y 倍"），不再纯模板句。
- [x] 分析完成后设置区自动收起、直接显示剪辑候选；后续 set_project_status 不再把
      设置区叠回来（offscreen 断言锁定，根因=`_refresh_data_mode` 无条件 setVisible）。
- [x] "分析服务/分析模型"下拉（跟随全局 / 各服务 / 型号），`_apply_ai_override` deepcopy
      覆写只作用于当次调用（全局 settings 不被污染，纯函数单测）。
- [x] LLM 排序失败回退本地时，设置区状态显示原因（`set_analysis_note` + 生命周期管理）。
- [x] `test_p63` 存量绿（2 失败=HEAD 存量，stash 对照确认）；新增 13 项守护全绿；
      相关回归（p64/p66/p71/p72/p6_stage/p8a×2/p65）与 HEAD 基线一致。

## Tasks（全部完成）

- T1 双路召回：`SEMANTIC_SUBTITLE_PATTERN`（语义正则增强）在弹幕模式下也运行；
  `local_spike_windows` 增加 reaction 质量准入（`quality_reactions=5`）+
  `fallback_to_top=False`（均匀弹幕不再伪造候选；XML-only 兜底移到 discover 尾部）。
- T2 聚类与长片段：`cluster_windows`（gap≤60s）+ `bump(full_span=True)`；
  `_cluster_evidence/_cluster_quotes` 聚合证据；NMS gap-merge
  （阈值 `max(10s, min(45s, 0.25*min(span)))`）；UI 上限 3600s+min/max 联动；
  LLM prompt 允许长事件完整范围 + `stream_duration_ms`；长窗口 transcript 跨段采样
  （端点含尾，limit 24→60）。
- T3 证据呈现：cluster reasons 拆行（reason=首行人类可读+evidence rows=其余）；
  卡片 evidence 默认可见+与"观众在说"去重；`_danmaku_evidence` 白话化
  （"弹幕 N 条，约为平时的 X 倍"）；时钟带时长（`26分36秒`）；核心/保留合并单行；
  标题 18 字标点优先断句+助词回退（`_scan_title`）；`set_analysis_note` 回退提示。
- T4 自动收起：`_apply_stage` 统一舞台可见性（settings/candidates 互斥、候选页隐藏
  设置按钮/摘要/折叠按钮、展开时隐藏摘要行）；`reload_candidates` 切候选页+计数标题。
- T5 模型选择：分析服务/分析模型双下拉 + QSettings("2ByteASR","ClipAssistant") 偏好；
  payload 传 ai_service/model；analyzer `_apply_ai_override` deepcopy 覆写。
- T6 测试：`tests/test_round29_clip_recall_quality.py` 13 项 + p63 存量断言同步
  （detected_data→subtitle_status）。
- T7 headed 验证 `scripts/verify_round29_clip_assistant_headed.py` 12/12 + agy 五轮评审。

## Verification strategy（已执行）

- 单测：13 新增全绿；p63 除 2 项 HEAD 存量失败全绿；p64/p66/p71/p72/p6_stage/p8a×2/p65
  分文件与 HEAD 基线一致（组合进程内的 p64/p65 两项失败 stash 对照同为存量）。
- headed：合成 36 分钟工程（5–30min 高能弧 + 32min 安静夸赞段）+ 合成弹幕 XML，
  12/12 PASS（长弧 1 候选 1596s、无碎裂、自动收起、二次 set_project_status 不回叠、
  证据默认可见、3600s、模型下拉联动）。
- agy 视觉评审五轮：4.8 → 6.6 → 7.7 → 8.0 → **9.1/10 可交付**（评审记录
  `tmp/review/round29-clip-agy*.txt`）。关键迭代：证据白话化去黑话、理由/证据去重、
  按钮归位卡片底部、幽灵收起按钮、状态三重复读→数据组单处、Tab 选中态主题色、
  标题断句、滚动条细轨+边距。

## Decisions

- 聚类 gap=60s：30s 窗口连续高能=同一事件；>60s 空窗视为事件间歇（LLM 仍可跨窗给范围）。
- gap-merge 阈值 `max(10s, min(45s, 0.25*min(span_a, span_b)))`：近邻重复合并，
  独立事件（40-65s vs 90-110s）不误合并。
- 模型选择为**调用点覆写**（deepcopy settings + activate_ai_service），
  不落 runtime settings——与 Provider Profile 唯一事实源不冲突（全局默认不变）。
- 3600s 上限（60 分钟）覆盖"30 分钟以上"诉求且防误操作填全天。
- 标题生成只信**信号窗口内**的台词（cluster 范围含无关安静 cue，曾把密集灌水字幕
  当标题——测试实证后收紧）。
- 均匀弹幕流不再伪造 top-window 候选（旧 `fallback_to_top` 行为在融合召回下会盖过
  字幕语义信号）；XML-only 模式的"至少有结果"保证移到所有信号都为空时。

## Findings

- 自动收不起的根因：`_refresh_data_mode` 在每次 `set_project_status`（autosave/dirty
  flush 高频触发）里无条件 `config_body.setVisible(True)`，与候选列表竖向叠加。
- p63 两项 HEAD 存量失败：①`test_grok_cli_request_uses_direct_completion_contract`
  期望 `--reasoning-effort low`（二十八轮"Grok 默认最高推理"后失同步）；②
  `test_provider_factory_keeps_transports_distinct` 用裸 flat settings 断言 transport，
  在 live profile 解析下回落 grok。已录 KI-15。
- 合成弹幕的"活动→静止"边界窗口 baseline 减半产生伪峰（spike=2×）——测试数据要
  全程均匀，或接受边界伪峰。
- QListWidget 卡片操作按钮顺序：actions 必须最后 addLayout（evidence 默认可见后，
  先加 actions 会把证据挤到按钮下面，agy 第三轮点名）。

## Progress

- 2026-09-04 全部任务完成：源码 5 文件 + 测试 2 文件 + headed 脚本 + 五轮 agy 评审
  （9.1/10 可交付）。EXE 待随下一轮重建。

## Blockers

- 无。待用户真机验证（真实弹幕 XML + 字幕工程跑一次分析）。
