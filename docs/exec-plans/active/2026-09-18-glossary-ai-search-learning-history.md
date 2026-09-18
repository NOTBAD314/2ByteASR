# 2026-09-18 术语库 AI 检索 / Studio 学习闭环 / 识别记录恢复

## Goal

1. 术语库页面：打开即见全部词条（内置参考 + 已确认），统一主列表/筛选/详情/统计口径；来源、状态、启用三分。
2. 页面直接选择 AI → 联网建立/更新游戏词库（真实检索、差异预览、幂等入库、批量队列）。
3. Studio 人工修改 → 待学习候选闭环（单次可见、查找替换接入、撤销/重做正确回退、来源标记、未归属处理）。
4. 修复"识别记录始终为空"（根因=报告写入安装目录 reports，每次重建 EXE 历史被挪走）+ 路由高亮错位。

## Non-goals

- 不动播放器/时间轴渲染/导出/主转写 Runtime。
- 不改 Recognition 结果 schema、`.2byteproj` 工程格式、settings schema（learned_game_terms.json 只做**增量字段**，读取向后兼容）。
- 不为 Skills 造新代理框架；复用 provider broker / AIClient / fetch_web_text / 现有任务调度。

## 根因（已核实）

- **R1 识别记录为空**：`reporting.py` REPORT_ROOT = `PROJECT_ROOT/reports`（frozen=exe 目录）。每次重建 dist，旧包整体挪到 `dist-prev-*-prebuild`，历史 JSON 全部留在旧目录；新包 reports 从空开始（实测 `dist/2ByteASR/reports` 只有 startup-trace）。仓库根 reports/ 最新到 8月30日；dist-prev-8cd1730-prebuild/reports 有 9月17日报告。
- **R2 路由高亮错位**：`_open_recognition_history`（ui.py:4204）只 `_switch_page`，不像工坊/术语库那样复位 nav checked 态。用户在识别记录页点过"模型工坊"后再切回 → 内容是历史、高亮停在工坊。
- **R3 待学习不可见**：`glossary_learning.DEFAULT_THRESHOLD=3`，单次修改 status=collecting 完全不显示；查找替换三条路径（replace_next/replace_all/apply_occurrences）不接学习、不更新基线；`BatchReplaceTextCommand` 无 origin。
- **R4 内置参考藏起来**：主表只装 user_confirmed mappings；内置参考在独立折叠区（QListWidget）。108（去重并集）vs 152（59+21+72 原始和）口径分裂。
- **R5 无 AI 入口**：智能建词只有"复制提示词→手动贴 TSV"；已有 provider 级联网（domain_terms._discover_term_batch：CLI enable_search / bailian forced_search）与 SSRF 安全抓取（smart_glossary.fetch_web_text）但没接到词库更新。

## Tasks / Progress

- [x] 调研（四个探索代理 + 实证 QUndoStack merge 语义：push 先 redo 再 merge，undo 整链一步）
- [x] A 识别记录（f03b3aa）：稳定根+多根去重+修复索引+归档+路由高亮。**真实验证：56 条历史记录恢复（含 dist-prev-8cd1730 的 9-17 蓝色星原报告），0 解析失败，原件保留**
- [x] B 学习闭环（7b671c6）：阈值 1/token 证据/undo 回退/redo 幂等/查找替换三入口/AI 来源隔离/接受保来源。真实 SubtitleStudioPage 集成 6 测
- [x] C 主列表统一（a26e6ae）：108 词条默认展示、分类全中文（profile 17 英文 key 映射）、隐藏持久化+管线排除、空态区分、152→108 口径统一。真实验证：绝区零统一表 108 行（107 参考+1 隐藏→清理后 108 参考）
- [x] D AI 检索（d1af3ef）：glossary_skill.py+SKILL.md+选择器+差异预览+幂等入库+会话撤销。11 测（含入库词进入 polish 词表链）
- [x] E 批量队列（随 D）：顺序执行/取消即停/逐游戏结果/仅自动应用安全项
- [x] F 测试：新增 4 文件 32 项 + 既有更新，**分文件全绿**（项目约定分文件跑，跨文件同进程有已知 Qt 污染）；真实 UI 验证脚本 tmp/verify_glossary_ui.py 11 项全过 + 3 截图视觉审查（分类中文化/布局/高亮）
- [x] EXE staged 重建入位 + 冻结冒烟（见下方 Progress 记录）
- [x] 文档：PROJECT_STATE 快照 + recognition/studio 架构补记

## Findings

- Qt push() 先调 redo() 再尝试 merge（实证），故命令钩子每击键都会触发——去抖提交必须留在 controller 侧。
- `LEARNED_TERMS_PATH`/`REPORT_ROOT` 均为 import 时常量：**monkeypatch setenv 无效**，测试必须直接替换属性。首轮测试曾因此把 2 条隐藏词写进真实用户词库，已当场恢复（803 条映射原样），并已改用属性替换。
- test_studio_cue_controller 2 失败（_delete_current 局部 import / 10k 事务）为 HEAD 存量，与本轮无关。
- 用户全局默认 AI=gemini HTTP（无服务端搜索）→ 页面能力圆点如实显示"○ 无服务端搜索"，切换到 Grok Account 即点亮——符合"明确显示缺少哪项能力"要求。

## 2026-09-18 VI 真实联网轮（fd2dc89+786e20d，EXE 已重建入位）

上一节的两项未验证已闭环：

- **真实联网检索已完成**（Grok grok-4.6 oauth + Antigravity gemini-3.8-flash-high 双路线，证据=CLI 真实工具结果包）。四轮迭代修复：agy stdin 前缀禁工具子句（enable_search 静默失效根因）、输出预算 120词/4k→64词/16k（模型曾丢弃全部来源字段）、sources 字符串数组双形态解析、prompt 版本新增优先+来源必填。
- **冻结 EXE 真实联网闭环**：`--glossary-update-self-test` 无头入口（786e20d），终末地 62 候选 62 官方/社区来源、296s、exit-0。
- 质量评估（固定基准 tmp/glossary-live-round/baselines.json，评估前固定）：绝区零 官方角色 59/60、**实装新增 7/7、未实装 0 泄漏**（塞维里安/菲欧妮 3.3 实装经核实排除出基准，软件行为正确）、核心机制 18/20、社区 6/6；原神 7.0 实装 2/2、**未实装预告 0 泄漏**、650→750 增量安全（既有纠错保留）；终末地 近期 3/4（提弗洛斯缺）。来源抽查 6/7 页面核对支持、1 条反爬降档 fetchable_unconfirmed。
- 产品闭环 UI 7/7（真实点击：选AI→能力点亮→更新→预览63行→应用→主表1→133→canonical 64→撤销132条精确回退→全局AI未动）。
- 失败注入 7 项（坏JSON/429/批中断盘/空增量/部分无来源/取消/批量隔离）+ 局部回归 10 文件 108/108 分文件全绿。
- 隔离与保护：子进程 LOCALAPPDATA 四路径核验；真实词库前后 sha256+逐字段一致（803 映射）；测试隔离缺口两处修补（apply 会话历史曾写真实目录，已清理+patch）。
- Provider 结论：A类=Grok CLI/antigravity CLI；bailian 密钥 401（真实认证失效，待用户处理）；Gemini HTTP 无密钥；deepseek/openai 无服务端搜索（C类）。
- 台账：tmp/glossary-live-round/call-ledger.jsonl（Grok 全量更新 ~$0.47/次实测一次，冻结自检费用未回传标 unknown）。
- EXE：786e20d Dirty=False，Build Truth 638/341/1/4 零差异，12,709,245B / SHA256 `6260aa6492920068b98eeea56831e8ec288e38f0ec42f520a3fd2665a1ea9a2f`；旧包备份 dist-prev-d39bbae-prebuild；运行期残留已清。

## 未验证（如实声明）

- （2026-09-18 VI 已闭环，见上节。）
- UI 内点按"联网更新"的用户主观体验（耗时 5-7 分钟/次）待用户真机验收；建议先用批量队列对小词库游戏试跑。

## Decisions

- D1 报告根：新写 `%LOCALAPPDATA%/2ByteASR/reports`（跨重建稳定）；读侧多根并集；同媒体新任务落盘时旧报告按 started_at 归档改名（同任务多阶段报告仍是单文件=单记录；同媒体真识别两次保留两条）。身份键=(media.path, started_at)。
- D2 学习证据：evidence token=uuid（typing 链=命令级 token，去抖提交时生成）；undo 事件回退该 cue 自基线以来 after_text≠恢复文本的 token；accepted 条目证据清零保留确认记录。schema v3 向后兼容读（legacy occurrence_count 转 legacy 证据）。
- D3 隐藏内置词：learned_game_terms.json games[identity].hidden_reference_terms[]（增量字段）；subtitle_core 两个加载器加 include_hidden 参数（默认 False=管线/计数不含隐藏，UI 列表 True 显示"已隐藏"+恢复）。AI 更新/智能建词/内置确认均跳过隐藏词 → 不会悄悄复活。
- D4 AI 能力矩阵：provider_search（grok/antigravity CLI、bailian HTTP）| url_fetch（本地抓取，恒有）。无 provider_search → 明确提示缺服务端搜索 + 降级"已有资料整理"。禁止无证据标注"已联网核实"（复用 search_evidence 门槛）。
- D5 本次覆盖选择器：deep-copy settings 覆写 polish_* 字段传入 provider_for_stage；不动全局配置、不重填密钥。

## Blockers

- （无）
