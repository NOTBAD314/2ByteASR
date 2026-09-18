# 2026-09-18 VII 轮：术语库完整建库 + 全局任务状态 + 预览重做

## Goal

用户三张截图三组问题，九大节需求：
1. **任务状态全局化**：运行中任务在切换词库后不可见/按钮重亮/点击才报"已有任务"。任务要有独立身份（ID/目标游戏/模式/AI/阶段/批次），持续可见任务栏，结果归属正确，可取消/排队。
2. **完整建库 ≠ 一轮补词**：379s/64 候选多数非核心（"都市秩序部/锋御"），"马娘"作为主词挂希格莉德别名（方向反+跨游戏污染）。改为**清单式**：先检索官方目录页 → 程序提取基础名称 → 分批交给 AI 只做分类/别名/证据 → 社区用语补搜 → 与现有词库比缺口。canonical 来自目录，昵称只能当别名。
3. **预览重做**：780×610 小窗、URL 挤 60px 窄列撑高行。改大窗口 + Model-View 表（短站点名列）+ 详情区完整链接 + 筛选 + "选择已核对的核心词"。

## 现状核实（本轮亲测，不承袭上轮报告）

- `_update_worker` 挂 dialog 实例（main_ui_glossary.py:421/2660）；`refresh_current_game` 在 1710-1725 无条件 `ai_update_button.setEnabled(bool(game))` → 切游戏按钮重亮，`_start_ai_update` 里 `isRunning()` 才 toast"已有任务"。根因链闭合。
- `run_term_search` 单次调用 MAX_TERMS_PER_UPDATE=64 封顶整个响应（normalize:340）。64 是**单响应**上限不是词库完整性上限——本轮分批绕开。
- `StructuredWikiSource`/`fetch_web_text`（SSRF 门+重定向跳数）已存在，可直接复用做目录页抓取+程序提取。
- 内置参考有「11号」与「「11号」」引号重复、自重复别名（席德(别名 席德)）——展示层归一。

## Non-goals

- 不改 learned_game_terms.json / .2byteasr / settings schema（用户数据契约）。
- 不做目录页爬虫框架（复用 fetch_web_text，上限 8 页）。
- 不为绝区零硬编码角色名单（所有名称来自运行时检索的目录页）。

## 方案

### 新文件 `twobyteasr/glossary_build.py`（纯 Python 引擎）

`run_full_library_update(legacy, game_name, settings, progress, cancel_check, resume=None)`：

- **阶段 1 目录发现**（1 次 AI 调用，带搜索）：返回 `{current_version, catalogs:[{url,title,covers}], notes}`；CATALOG_SCHEMA 契约。
- **阶段 2 页面抓取**（程序）：fetch_web_text 逐页（≤8 页），SSRF 门复用。
- **阶段 3 程序提取名称**：StructuredWikiSource.collect → 名称清单（按类别），过滤已有（缺口驱动）。
- **阶段 4 分批整理**（每批 ≤40 名称，AI 调用**不带搜索**——快且便宜）：输入 `[{name, hint_category, source_id}]` + 来源表 `[{id,url,title}]`；输出每名称 `{name, keep, category, aliases, priority, sources:[source_id], evidence}`。程序把 source_id 映射回 URL。上限 12 批，超出按类别优先级（角色>技能>物品）截断并在结果里报告覆盖率。
- **阶段 5 社区用语补搜**（1 次 AI 调用，带搜索）：玩家用语/机制，≤24 词。
- **阶段 6 diff**：复用 diff_term_updates；候选带 `verification`（page_verified：名称出现在抓取页文本中 / sourced：仅 URL / none）。
- **检查点**：任务取消/失败后把 `{catalogs, names_by_category, processed, candidates}` 存任务文件；resume 跳过阶段 1-3。

### 新文件 `twobyteasr/glossary_task_manager.py`

`GlossaryTaskState`（task_id/game/mode/service/model/started_at/stage/stage_note/batch_done/batch_total/candidates counters/status/result/error/last_event_at）
`GlossaryUpdateManager(QObject)` 单例（reset() 供测试）：
- `submit(game, mode, settings)` → 去重（同游戏+模式 running/queued 返回已有 task_id）
- 串行队列（并发=1），信号：task_list_changed/task_progress/task_finished/task_failed
- 迟到回调防护：task_id 代次校验，取消后迟到结果丢弃
- 结果归属：task.game 固定于提交时

### UI

- `main_ui_glossary`：任务栏 TaskStrip（常驻：游戏/AI/耗时 1s 刷新/阶段/批次 i/N/候选计数/查看候选/取消）；refresh 门控改看 manager；完成 toast 带 game 归属；引号归一去重进统一表。
- `glossary_skill_ui`：ReviewDialog 重构（QAbstractTableModel、(1180,760) 窗、筛选行、详情区、来源短列"站点 ×N + 核对态"、按钮"选择已核对的核心词"、应用所选(N) 实时计数、滚动位置保持）。

## Acceptance criteria

1. 更新中切到其它游戏：按钮语义正确（"查看任务"/可排队新任务），任务栏持续显示进度（游戏/耗时/阶段/批次/候选数），无"已有任务在运行"式冲突。8 项交互逐条 headed 验证。
2. 绝区零完整补全（隔离副本=真实 108 参考起点，Grok 真联网）：角色类覆盖独立核对基准 ≥90%；无"未实装"泄漏；无昵称当主词（canonical 必须目录核对或官方来源）；跨游戏词标记不自动采用。
3. 预览：主表行高不因 URL 撑高；详情区可见完整链接；筛选/排序/全选核心词工作；64+ 行流畅。
4. 计数全部脚本计算（新增规范词/别名补充/映射分开，不把别名补充宣传成新增词条）。
5. 测试隔离：不写真实词库/会话/报告（autouse patch + 前后语义核验）。
6. EXE 重建 + 冻结有界面真实联网闭环（argv UI loop 入口，截图留证）。

## Tasks / Progress

- [x] R1 根因链核实（代码层复现，无需 headed）
- [ ] R3 引擎 glossary_build.py
- [ ] R4 引号归一+跨游戏标记
- [ ] R2 任务管理器
- [ ] R6 预览重构
- [ ] R5 任务栏+按钮语义
- [ ] R7 单测+隔离验证
- [ ] R8 真实完整补全+覆盖评估+交互验证
- [ ] R9 EXE+收口

## Decisions

- canonical 只能来自目录核对（page_verified）或带官方域 URL 的来源；昵称/社区词只能作为别名或 community 词条（checked_by_default=False）。
- 单批 AI 调用 ≤40 名称、全局 ≤12 整理批+2 搜索批——"完整建库"以目录覆盖为准，不以固定词数为完成标准。
- 阶段 4 不带搜索：资料已在程序手里（抓取的页面文本作为 user payload 节选），模型只做分类/别名——速度与费用数量级下降。

## Blockers

无。
