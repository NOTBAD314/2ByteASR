# 2026-10-17 本机 MCP：Claude Desktop 配置被覆盖的原因与提示、Claude Code 一键写入、术语库工具

## 一句话

2026-10-16 23:21 兔白把 `2byteasr` 写进了 Claude Desktop（商店版）的配置，可 7 分钟后配置里就没有了，用户在 Claude 里看不到兔白的工具。查明原因是 **Claude Desktop 只在启动时读这个文件，运行中每次改自己的设置都会用内存里的旧内容重写它**。本轮让设置页在 Claude 运行时先说明、要求先完全退出 Claude 再写入，写入后核对、被覆盖时说清楚；另外可一键写入 Claude Code 的用户级配置；并新增术语库的 MCP 工具（列出、搜索、预览增删改，经程序内批准后用现有写入函数保存）。

## Goal

1. 用户点“写入 Claude Desktop 配置”时，如果 Claude 正在运行，程序说明原因并不写入；Claude 已退出时写入并立即核对。之后若条目被别的程序删掉，状态行说“已被覆盖”，而不是只说“尚未写入”。
2. 设置页能一键把兔白写进 Claude Code 的用户级配置（Claude Desktop 里的 Code 页和命令行 Claude Code 都用这份），写入前备份、只动 `2byteasr` 一项。
3. 外部 AI 能列出术语库、搜索词条，并提出新增 / 修改 / 删除映射的计划；只有用户在兔白里点“批准”才写入，写入走 `subtitle_core` 现有的 `add_learned_mapping` / `edit_learned_mapping` / `delete_learned_mappings`（每次重新读文件）。

## Non-goals

- 不自动重写 Claude Desktop 的配置（不在启动时偷偷补写）；不重启、不关闭用户的 Claude。
- 不改 `.2byteasr` 工程格式、识别结果 schema；不改 `subtitle_core.py`（另一个会话正在改术语库相关代码）。
- 不做术语库的新建、改名、删除整个库、“给 AI 的说明”编辑；不做内置参考名（`game_profiles.json`、`lexicons/`）的修改。
- 术语库修改不进 Studio 撤销栈，本轮不提供 `undo_plan`（见 Decisions）。

## Acceptance criteria

1. 测试里（APPDATA/LOCALAPPDATA/home 全指向 tmp）：Claude 运行时点写入 → 不写文件、说明“先完全退出”；Claude 未运行 → 写入、核对成功；写入后配置被换成不含条目的内容 → 状态为“已被覆盖”；移除后标记清除。
2. 识别 Claude Desktop 进程只认安装目录（商店版 `WindowsApps\Claude_*`、普通版 `AnthropicClaude`），不把 Claude Code 自带的 `claude.exe`（`…\claude-code\<版本>\`）算进去；拿不到进程信息时不阻止写入。
3. Claude Code 写入：合并进 `~/.claude.json` 顶层 `mcpServers`，其他内容逐项不变，先备份，坏 JSON 不改；状态能分已写入 / 指向别处 / 尚未写入。
4. 术语库：未开启“允许查看和修改术语库”时三个工具都被拒；开启后能列出库、按词搜索；预览不改文件；批准后文件按计划改变、拒绝后不变；预览之后库被别处改过 → 计划作废；别名（from≠to）在工具说明、计划警告和批准对话框里都说明“确认后会把所有这段文字替换掉”；词条文字在对话框里按纯文本显示。
5. 官方 SDK 客户端经 stdio 能看到新工具并走完一次术语库预览→批准。
6. 真实窗口（私有桌面）：设置页新开关与按钮显示正常；一次术语库计划的批准对话框截图；术语库页刷新后看到新词条。
7. 新界面文字有英、日、韩、繁中。

## Current state（2026-10-17 动手前）

- `local_mcp/mcp_clients.py` 合并写入 Claude Desktop 配置（商店版写包内副本，先备份），之后只靠每秒读文件显示“已写入 / 尚未写入”，不知道 Claude 是否在运行，也不知道自己写过。步骤文字是“先写入，再完全退出 Claude 再打开”。
- Claude Code 只有“复制命令”（`claude mcp add --scope user …`）。
- MCP 工具只针对 Studio 当前打开的工程；没有术语库工具。

## Findings

**配置为什么没了（只读核对，2026-10-17 00:2x）**

- 用户的 Claude Desktop 是商店版（MSIX），读 `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude\claude_desktop_config.json`。
- 兔白写入前的备份 `…json.2byteasr-backup-20261016-232128`（23:21:28）和现在的文件结构完全一样（都没有 `mcpServers`），唯一不同是 Claude 自己的偏好 `preferences.epitaxyPrefs["desktop-frame.paneStore.v1"].state.lastPrimaryCodeSession.id`——也就是 Claude 自己记录“上次看的 Code 会话”。
- Claude 的日志 `…\LocalCache\Local\Claude\logs\main.log`：最近一次 “Reading claude_desktop_config.json” 是 2026-10-16 11:21:55（那次启动）；之后有 368 次 “Config file written”，兔白写入后的第一次是 23:22:00，正好是切换 Code 会话的时刻。之后 23:25–23:28 又写了 8 次。
- 结论：Claude Desktop 运行时不重新读这个文件，改自己的设置时把内存里的整份配置写回去，外部加进去的 `mcpServers` 就被覆盖。所以必须**先完全退出 Claude（托盘图标 → 退出），再写入，再打开**；现在的步骤顺序（先写再退出）在 Claude 开着的时候必然失败。
- 正在运行的进程：商店版主程序 `C:\Program Files\WindowsApps\Claude_2.42304.0.0_x64__pzs8sxrjxfjjc\app\claude.exe`（12 个进程，含 Electron 子进程）；Claude Code 是 `…\LocalCache\Roaming\Claude\claude-code\2.1.29x\…\claude.exe`，同名，不能只看进程名。`psutil 7.2.2` 已在主运行环境，产品代码已有使用。
- Claude Desktop 里 Code 会话启动日志 `mcp_config=stdio:0/sdk:20/http:0`：当时两份配置里都没有 stdio 服务器。
- 官方文档（2026-10-17 查）：Claude Code 用户级服务器在 `~/.claude.json` 顶层 `mcpServers`（设了 `CLAUDE_CONFIG_DIR` 时在那里），stdio 条目写法 `{"type":"stdio","command","args","env"}`，文档写明的添加方式只有 `claude mcp add --scope user` / `add-json`，没有说明手改这个文件、也没有说明正在运行的会话会不会覆盖外部修改（https://code.claude.com/docs/en/mcp.md 、mcp-quickstart.md）。Claude Desktop 的 Code 页会读 `claude_desktop_config.json`、`~/.claude.json` 用户级和 `.mcp.json`，同名时以前者为准（https://code.claude.com/docs/en/desktop.md ）。MCP 官方说明写“保存后完全退出 Claude Desktop 再打开”，没写它会重写文件。
- `psutil` 第一次全量扫描进程在这台电脑上要 2.5 s（之后约 20 ms），放在设置页每秒刷新里不行；改用 Windows 进程快照，每次约 20 ms。

**术语库写入**

- 个人术语库在 `%LOCALAPPDATA%\2ByteASR\learned_game_terms.json` 的 `games[<库 id>].mappings`；每次写入 `_touch_glossary_entry` 把该库 `revision` 加 1，可用来判断“预览之后库被改过”。
- `add_learned_mapping` 遇到同一个 from 已确认指向别的词会抛 `ValueError`（别名冲突）；`origin == "手动"` 且 from==to 时会改写已有大小写。`edit_learned_mapping` 按 `(from, to)` 找原行。`delete_learned_mappings` 按 `(from, to)` 精确删除。三者都先 `load_learned_term_payload(strict=True)` 重新读文件再原子写回。
- 已确认的别名（from≠to）在识别后整理与字幕里按字面子串全局替换，不看词边界；from==to 只是热词提示。
- 写入函数用 `clean_subtitle_text` 清理文字，会去掉弯引号和全角括号（“外部 AI（MCP）”会变成“外部 AIMCP”）；所以预览也先按同样规则清理，计划里显示的就是会存下的写法。
- 录音文件识别（Filetrans）的热词上限在 `providers/qwen31_asr.py`：含非 ASCII 字符最多 15 个字、纯 ASCII 最多 7 个空格（8 个词），超过整场报错。

## Tasks

- [x] 计划（本文件）
- [x] `mcp_clients`：Claude Desktop 进程识别、写入后核对、写入标记与“已被覆盖”状态；Claude Code 用户级配置位置、写入与状态
- [x] 设置页：步骤改为先退出 Claude；运行时不写入并说明；Claude Code 写入按钮；新开关“允许查看和修改术语库”
- [x] 术语库工具：`mcp_glossary`（列出、搜索、预览、套用）、桥接 op、stdio 工具、批准对话框说明、套用后刷新术语库页
- [x] 测试：`test_mcp_clients.py`、`test_mcp_bridge.py`（含官方 SDK 客户端）
- [x] 真实窗口检查（私有桌面）
- [x] 翻译（英日韩 37 条、繁中 37 条）、文档（PROJECT_STATE、RECENT_CHANGES、architecture/studio.md、ADR 0126、VERIFICATION）
- [x] 提交：本地分支 `claude/mcp-glossary-20261017`（`98a8bda2` 共享工作区快照、`21842f03` 本轮），共享工作区未打包
- [ ] 打包进日常要用户决定；真实 Claude Desktop 连接要用户先完全退出 Claude 再点写入；真实 Claude Code 写入没试

## Decisions

- D1 **不自动补写 Claude 的配置**：写别的程序的设置要用户点按钮；程序只说明原因、显示“已被覆盖”。启动时自动补写在 Claude 开着时同样会被覆盖，且用户不知情。
- D2 **Claude 运行时不写入**（不给“仍要写入”）：日志证明写了也会在几秒到几分钟内被覆盖。拿不到进程信息（无 psutil、权限）时不阻止，写入后照常核对。
- D3 **写入标记**存在兔白自己的数据目录 `mcp/clients.json`（记录写入的配置路径与时间），不放进设置文件；移除条目时清掉。
- D4 **术语库权限单独一个开关**（设置 `mcp.allow_glossary`，新增可选字段，默认关）：术语库对所有工程通用，和“授权范围内的字幕”不是一类数据。提出修改还需要“允许提出修改”。
- D5 **术语库计划不能 `undo_plan`**：它写的是术语库文件，不在 Studio 撤销栈里；反向添加会丢掉原行的来源、理由等字段。批准对话框写明“直接保存到术语库，不能用撤销”；计划结果里保留修改前的内容，需要时可再提一个反向计划。
- D6 **外部 AI 新增的映射来源记为“外部 AI”（写入函数会去掉括号，所以不带“（MCP）”）**：之后在术语库页能看出哪些是从外部 AI 加的；它不是“手动”，所以不会改写已有写法的大小写。

## Progress

- 2026-10-17 00:2x：原因查清（见 Findings），计划写好。
- 00:30–00:45：代码与测试。`test_mcp_clients.py` 13 项、`test_mcp_bridge.py` 18 项全部通过（新增：被覆盖的状态、写后读回、只认 Claude Desktop 进程、真实进程快照、Claude Code 合并写入、运行中拒绝写入的设置页；术语库权限、列出与搜索、预览不改文件且批准后才保存、冲突/未知行/同一行改两次/过期/纯文本、文字清理、官方 SDK 客户端走完术语库预览与批准）。相邻测试文件：`test_package_layout`、`test_ui_localization`、`test_zh_hant_ui`、`test_shortcut_registry`、`test_theme_catalog`、`test_modal_acceptance_driver` 全过；`test_i18n_round::test_no_cjk_left_in_english_translations`（英文译文里本来就有 18 条带中文，改动前后都是 18）与 `test_application_presentation::test_settings_save_roundtrips_existing_preferences`（断言设置对话框 4 页，实际早已是 7 页）在改动前就失败，与本轮无关。
- 00:40、00:42：真实窗口（私有桌面、隔离数据、官方 SDK 客户端，`scripts/verify_mcp_headed.py`）两次都 30/30 通过、进程正常退出、素材未改动（`tmp/mcp-glossary-20261017/run1`、`run2`）。新增的 8 项：Claude 运行时写入被拒并说明原因、文件不变；条目被覆盖后状态说“被 Claude 覆盖了”并能再写入；Claude Code 配置写入为 stdio 且其他键不变；术语库开关保存；术语库列出/搜索/预览不改文件/批准保存/`undo_plan` 被拒；批准对话框纯文本、带别名警告、按钮“批准并保存”；文件里新行来源“外部 AI”；打开着的术语库页不用重开就显示新行。第一次截图发现第 2 步仍是“先安装 Claude Desktop”（步骤只在打开对话框时算一次），改为随状态刷新后第二次截图正确。“Claude 在运行”在真实窗口里是模拟的（进程检查看的是整台电脑，这台电脑上 Claude 确实开着，真实检测结果记在 `real_claude_desktop_started`）。
- 核对：真实 Claude 配置旁没有新的兔白备份，`~/.claude.json` 里没有 `2byteasr`，真实术语库文件最后修改在测试开始之前，真实数据目录的 `mcp/` 下没有 `clients.json`。
- 00:50：提交到本地分支 `claude/mcp-glossary-20261017`（不碰共享索引；基底 `98a8bda2` = 当时的共享工作区去掉本轮内容，本轮 `21842f03`，23 个文件）。本计划与 ADR 0126 另提交到 `feature/subtitle-studio`。
