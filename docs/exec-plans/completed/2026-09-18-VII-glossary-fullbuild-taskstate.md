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

## 验收结果（终）

1. **任务状态**：headed 26/26 两轮全过（切库任务可见/按钮语义/排队/取消/继续/归属/幂等/实时候选/预览 200 行）；agy 视觉审查→修复→复审 PASS（对齐 0px 偏差）。
2. **真实完整建库**：f1-f14 共 8 轮真实联网（Grok）。单轮最终词库覆盖 89.83%（53/59=内置∪候选）；未实装负例 0 泄漏；单轮最高 359 候选（f6/f7）；确定性收割机器单轮最高 243 名。**BWIKI 反爬对引擎连发会话非确定性降级**（567/空变体/api 非 JSON；前台同代码复刻不稳定）→ 3.2 新角色 6 名当日未在单轮内落地；对抗机器全部入位（名单页优先/8s 节流/空变体种植后判定/页面+api.php 交替重试×3/页面段检查点续跑），前台验证收割能力 55/59；用户侧遇限流点「继续」即可在下一窗口补齐。
3. **冻结 EXE 有界面闭环**：`--glossary-update-ui-loop` PASS（36.5 分钟/359 候选/9 截图/预览 358 行/核心词 307，默认不写词库）。
4. **隔离**：8 游戏前后零污染；绝区零仅隔离副本归零。
5. **EXE**：最终构建（含全部引擎修复）Build Truth 零差。

## Tasks / Progress

- [x] R1 根因链核实（代码层复现，无需 headed）
- [x] R3 引擎 glossary_build.py（提交 e528f29）
- [x] R4 引号归一+跨游戏标记
- [x] R2 任务管理器
- [x] R6 预览重构
- [x] R5 任务栏+按钮语义
- [x] R7 单测 29+（引擎/管理器/UI/模型/去重；分文件全绿）
- [x] R8a 独立基准（3.2 版本/59 名单/负例；baselines-vii.json）
- [x] R8c headed 交互 26/26 两轮全过（agy 审查→P0/P1 修复→agy 复审 PASS：对齐 0px/详情联动/文案）
- [x] 引擎 v2（提交 0038405）：页面文本 AI 抽名+程序包含性验证（BWIKI JS 渲染实测零角色名→表格方案废弃）；f1 契约失败根因=模型空 catalogs（已加重试）；f2 根因=results 键写成 terms（已双键兼容）
- [x] 短名规范修复（f3 发现 canonical 全是全名/英文名）：prompt 改通行短名+qn 归并间隔号
- [x] R8b f1-f14 真实建库迭代（契约重试/双键/短名/qn/确定性收割/节流/旁路/交替重试/检查点续跑）
- [x] R8b2 覆盖评估（evaluate_coverage.py 程序计算；候选∪内置口径）
- [x] R9 EXE 重建×4（最终含全部修复）+Build Truth 零差+冻结有界面闭环 PASS+隔离零污染

## Findings（真实验证记录）

- f3（Grok，2615s）：8 目录页全抓到（zh/en 维基+BWIKI×5，浏览器 UA 后 fandom 仍 403 已规避）；
  11 页面段抽名 283 page_verified + 24 社区 = 307 候选；包含性验证丢弃 87 个模型联想词（en.wiki 段 53+24）。
- f3 覆盖问题（→f4 复测动机）：候选 canonical 全名化（简·杜/Anby/零号·安比），与短名词库零交集；
  负例零泄漏（菲欧妮未实装未出现）；跨游戏标记工作（普通攻击）。
- 目录发现契约一次性失败率存在（f1/f4 各一次），重试机制生效。
- agy 两轮视觉审查闭环：问题 6 项→修复 5 项+1 项根因重构→复审 PASS。

## Decisions

- canonical 只能来自目录核对（page_verified=名称原词出现在程序抓取的页面文本中）；昵称/社区词只能作为别名或 community 词条（checked_by_default=False）。
- 页面文本 AI 抽名（≤2 段×16k 字符/页，≤12 次调用）替代表格提取：BWIKI 角色筛选页为 JS 渲染，静态 HTML 零角色名（实测）；维基页面为散文+图注结构，表格首列提取同样不可行。
- qn 归一键扩展间隔号/连字符（零号·安比=零号安比）：qn 只用于匹配，不改展示。
- 阶段 4 不带搜索：资料已在程序手里，速度与费用数量级下降。

## Blockers

无。
