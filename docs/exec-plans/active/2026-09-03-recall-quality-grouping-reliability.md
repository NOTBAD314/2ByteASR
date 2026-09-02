# 2026-09-03 识别召回质量轮：断句可靠性 + 重复段时间轴崩坏 + 识别记录主题

## Goal

用户对 s4前瞻.wav（31 分钟三人对话）这次运行的四个抱怨，全部落到可证实的根因：

1. **断句不符合自然语句/换气** — 9/13 个断句批次回退本地（云端 CLI 超时→熔断雪崩），
   回退区只能用 MOSS 长段 + 本地均衡切分。
2. **时间轴大量错乱、"1 秒几十字"** — 主稿里存在同说话人"长段文本包含相邻短段文本 +
   时间重叠"的重复段（本单 7 对），下游同说话人 cue 碰撞被 normalize 推成 0.35s 阶梯串
   （实测最高 42.9 字/秒），同一段文字出现两次。
3. **识别记录页没有跟随主题** — RecognitionHistoryPage 使用静态 HISTORY_QSS，
   无 retheme_qss、无 refresh_theme_palette。
4. **速度** — 断句阶段超时重试+熔断浪费约 90-150s；回退后用户被迫重跑更浪费。

## 证据（来自本次运行 JSON + 缓存工件取证）

- `review_summary`: "AI 智能断句降级：9 / 13 个批次使用本地断句"。
- 事件序列：batch 1/3/4 `timeout`（45s 上限）→ `Provider 连续失败，circuit 已打开`（3 次失败即开 30s）
  → batch 6/8/9/11/12/13 瞬间回退。同一 CLI 传输的 polish 批次耗时 19-136s（timeout=120s），证明 45s 配置不足。
- SRT 分析：990 条 cue 中 30 条 ≥12 字/秒；20 条 0.35s 时长带 8-15 字；
  1620.0-1623.5 区间 10 条 cue 每条间隔精确 0.35s（= MIN_SUBTITLE_SECONDS 阶梯）。
- 缓存取证（`cache/91b459e6781078846ca40e0b`）：
  - S03 长段 [1582.01,1620.01] 251 字，其尾部 ~117 字与 3 个短段 [1607.98..1623.12] 文本重复；
  - S02 长段 [160.0,181.21] 66 字，文本 = 前/后多个短段的拼接；
  - S03 [1758.1,1762.4] 与 [1760.0,1762.4] 文本完全相同（单短段包含，现有去重要求 ≥2 短段所以漏掉）。
  - 现有 `_drop_redundant_cover_segments` 只处理"≥2 个时间完全包含的短段拼出 62-145% 长段文本"的全有全无情形。
- `final_text_conservation_recovery` 事件因重复文本触发全量本地重建，但重建输入 `segments` 本身含重复 → 成品仍重复。
- MOSS S03 58 段/502s → 主稿 56/498.5s：S03 并没有被 host 过滤明显丢弃（用户"很多字幕没识别成功"
  主要由重复/错乱区域与断句质量造成，非过滤）。

## Non-goals

- 不做 FireRed/Qwen GPU 阶段并行化（显存策略风险大，留下一轮）。
- 不改 `.2byteasr` 工程/Recognition schema、不改用户数据契约。
- 不动 polish 云端批次结构（其延迟由供应商决定）。

## Acceptance criteria

1. 用本次真实 moss.json 复现的三种重复形态（尾部覆盖 / 前缀+拼接覆盖 / 单段完全相同）
   在 `_drop_redundant_cover_segments` 后：同一说话人拼接文本中不再有 ≥10 字的重复子串；
   时间保持单调、非重复内容一字不丢（文字守恒）。
2. 人造 0.35s 阶梯串场景过 `normalize_cue_times` 后：单条最短时长 ≥
   max(0.35s, 字数/12 字每秒)（上限 5s），不再出现 >12 字/秒的成品条目。
3. 断句批次上限改为 GROUP_API_BATCH_MAX_CUES=10 / GROUP_API_BATCH_MAX_CHARS=1800，
   GROUPING_API_TIMEOUT_SECONDS=45→120（与同传输的 polish 对齐）；provider 熔断不再把
   `timeout` 计入失败次数（延迟≠供应商死亡）。
4. 缓存版本提升：firered_primary 10→11、TIMING_LOGIC_VERSION v9→v10、
   GROUP_LOGIC_VERSION v57→v58（老缓存不会带病命中）。
5. RecognitionHistoryPage：`build_history_page_qss(theme)` 走 retheme_qss + 历史 token 映射，
   实现 `refresh_theme_palette()`；offscreen 下深色主题的 styleSheet 与浅色不同且不含未映射浅色常量。
6. 新增测试全绿 + 受影响回归（timing/pipeline/golden/provider/recognition_history）全绿。

## Current state

- T1~T6 全部完成并验证；T7 完成（ca1ae67 已换入 dist）。
- **追加轮（用户断句反馈）**：U1~U3 完成并验证，EXE 待重建换入。

## Tasks / Progress

- [x] 取证：报告解析 + SRT 量化 + 缓存工件比对
- [x] T1 同说话人部分覆盖去重（`_strip_partial_duplicate_covers`，LCS≥6 连续字 + 时间邻近校验）
- [x] T2 断句可用性三件套（timeout 45→120 / 批次 10条1800字 / 熔断不计 timeout）
- [x] T3 normalize 阅读率护栏（量化与推挤两处，字数/12 字每秒、上限 5s）
- [x] T4 识别记录主题（build_history_page_qss + refresh_theme_palette + 28 个字面量 token 映射）
- [x] T5 缓存版本提升（firered_primary 10→11、timing-v10、group-v58→**v59**）
- [x] T6 测试：tests/test_recall_quality_round.py 9→**14 项** + 分文件回归全绿
- [x] T7 文档 + 分块提交 + EXE 重建换包（ca1ae67，Dirty=False）

### 追加轮（2026-09-03 用户反馈：缺首字挂上一块末尾 + 长字幕折行）

- [x] U1 词中切点挪移与合并门解耦：`repair_mid_word_adjacent_cues` 的"挪字修复"
      （不合并）允许跨换气级间隙（≤2s，`MID_WORD_MOVE_MAX_GAP_SECONDS`），
      真合并仍受 0.75s/5.05s 原门；说话人重叠锁定段时间冻结契约优先不动。
      根因：651.7s"面对"被 MOSS 原始段边界切开，0.9s 换气间隙 >0.75s 旧门直接放弃。
- [x] U2 回退舒适长度：`FALLBACK_COMFORT_MAX_CHARS=12`——本地回退不再保留 13-16 字
      MOSS 原句，走词感知 DP 重切（`comfort_max_chars` 罚项 30/字）；云端模型自己
      返回的 13-16 字完整成分不受限（语义优先）。
- [x] U3 Prompt 收紧：中位数 8 字、常见 5-10、软上限 12（12 字内说不完才允许 13-14）；
      新增规则 6 前半段"切点永远落在完整词的边缘，绝不许把下一句开头字留在上一条末尾"
      + "这个抵抗面｜对对"反例。GROUP_LOGIC_VERSION → v59。
- [x] 换包脚本 swap_staged_build.ps1 ASCII 化（PowerShell 5.x 无 BOM 中文=乱码解析炸裂）。
- [x] 验证：去重后真实 moss.json 全链路（去重→本地回退→词修复）249 段→1176 条，
      字符多重集守恒、>12 字 197→0、≥15 字 0、词跨界 0、>12.5 字/秒 0；
      "面对"案例修复为 `…这个抵抗｜面对对你必须…`。round 测试 14/14 + 回归 43 绿。

## 验证证据

- 真实 moss.json（249 段）过新去重：重复对 7→0；S01 全字守恒，S02/S03 各失去的
  55/100 字恰为重复副本；剥除日志 3 条与取证一一对应。
- 真实数据本地重建（build_local_source_cues→normalize）：989 条 cue，0 条 >12.5 字/秒
  （修复前 30 条 ≥12、最高 42.9 字/秒、20 条 0.35s 闪现）。
- 识别记录页 offscreen 截图像素验证：warm (246,243,235) / slate (41,52,58)；
  GLM 视觉复验 slate 主题统一、对比度通过（豆腐块为 offscreen 字体缺失，headed 正常）。
- 云端通道探针（用户 LOCALAPPDATA 真实配置）：validate READY + 真实补全返回 `{"ok":true}`。
- 新测试 9/9；timing/golden/pipeline/history/provider/theme/layout 分文件回归全绿。

## Findings / Decisions

- 重复段的修复放在 MOSS 主稿入口（两处调用点都经过 `_drop_redundant_cover_segments`），
  而不是 finalize 兜底：越早去重，下游 polish/grouping/final_timing 全都受益。
- 去重策略：同说话人 + 时间重叠 ≥50%（允许短段越界）+ 短段文本是长段文本的连续子串（≥6 字）→
  从长段删除被覆盖字符区间；≥85% 被覆盖则整段丢弃（复用现有语义）。截断后按原段 span 均匀映射
  重定 start/end（MOSS 原始段无 words）。
- 阅读率护栏只作用于 normalize 的"推挤"分支（阶梯串成因处），不新增全局重排，风险最小。

## Blockers

- 云端断句实际收益验证依赖 grok_cli 会话有效性；若已过期需用户交互重登（不做自动重登）。
