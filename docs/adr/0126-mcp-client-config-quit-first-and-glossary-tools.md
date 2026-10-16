# 0126 本机 MCP：Claude Desktop 开着时不写它的配置、可写入 Claude Code 用户配置；术语库工具经程序内批准保存

日期：2026-10-17　状态：采用（源码，未打包）　补充：[0106](0106-local-mcp-single-writer-and-speaker-role-groups.md)、[0111](0111-onboarding-display-punctuation-shortcut-registry-mcp-connection.md) 第 5 条

## 背景

- 2026-10-16 23:21 用户在设置页点了“写入 Claude Desktop 配置”，兔白写进了商店版 Claude 读的配置文件，可几分钟后条目就没了，Claude 里看不到兔白的工具。只读核对：Claude 的日志里最近一次读这个文件是当天 11:21:55（启动时）；兔白写入后 32 秒（23:22:00，切换 Code 会话时）Claude 写了一次文件；现在的文件和兔白写入前的备份只差 Claude 自己的一项偏好（“上次看的 Code 会话”）。也就是说 **Claude Desktop 运行时不重新读这个文件，改自己的设置时把内存里的整份配置写回去**，外部加的 `mcpServers` 被覆盖。设置页原来的步骤是“先写入、再完全退出 Claude”，在 Claude 开着时必然失败，状态也只会显示“尚未写入”。
- Claude Desktop 里的 Code 页和命令行 Claude Code 读的是 Claude Code 自己的配置（`~/.claude.json` 用户级 `mcpServers`，官方文档另说明 Code 页也会读 `claude_desktop_config.json`）。设置页对 Claude Code 只有“复制命令”。
- 用户想在 Claude 对话里管理术语库（查词、加别名、改写法、删错误条目）。MCP 原有工具只针对 Studio 打开的工程，没有术语库操作；上一个会话只能直接改 `learned_game_terms.json`。

## 决定

1. **Claude Desktop 开着时不写它的配置**：点“写入”时先看 Claude Desktop 是否在运行（只认安装目录里的 `claude.exe`：商店版 `WindowsApps\Claude_*`、普通版 `AnthropicClaude`；Claude Code 自带的同名 `claude.exe` 在 `…\claude-code\<版本>\`，不算），在运行就说明原因、要求先完全退出（托盘图标 → 退出，只关窗口不算），不写；看不到进程信息时不阻止。不提供“仍要写入”。步骤改为“先完全退出 → 写入 → 打开 Claude”。进程用 Windows 进程快照读取（约 20 ms；psutil 第一次全量扫描要 2.5 s），设置页最多 3 秒看一次。
2. **写入后立即读回核对**，并在兔白自己的数据目录记下写到了哪个文件、什么时候（`mcp/clients.json`，不放进设置文件）。之后条目不见了，状态显示“兔白 {时间} 写入的 2byteasr 被 Claude 覆盖了”，而不是“尚未写入”；Claude 在写入前就已打开时也会提醒它读不到、还会覆盖。“移除”清掉这条记录。
3. **不自动补写**：别的程序的设置只在用户点按钮时写；启动时自动补写在 Claude 开着时同样会被覆盖，且用户不知情。
4. **Claude Code 一键写入**：合并进 `~/.claude.json`（设了 `CLAUDE_CONFIG_DIR` 时用那里）顶层 `mcpServers`，条目带 `"type": "stdio"`，其他内容不变，先备份、坏 JSON 不改、写后读回；“复制命令”（`claude mcp add --scope user …`，官方文档写明的方式）保留。官方文档没有说明正在运行的 Claude Code 会不会覆盖外部修改，所以同样记录写入、显示“已经不在了”。
5. **术语库工具**：`list_glossaries`、`search_glossary`（只读）与 `preview_glossary_changes`（一次针对一个库：新增 / 修改 / 删除映射）。要设置页单独打开“允许查看和修改术语库”（设置 `mcp.allow_glossary`，新增可选字段，默认关）；提出修改还要“允许提出修改”。术语库对所有工程通用，不受“授权范围”限制。
6. **术语库计划同样只能经程序内批准**：预览按库当前内容核对（行是否存在、别名冲突、写入函数会保留的已有写法、写入函数自己的文字清理），绑定该库存储内容的摘要；之后库有任何变化，计划作废。批准后按顺序调用 `subtitle_core` 现有的 `add_learned_mapping` / `edit_learned_mapping` / `delete_learned_mappings`（每次重新读文件、原子写回），遇到第一个拒绝即停并说明哪些已保存。外部 AI 新增的映射来源记为“外部 AI”。
7. **术语库修改不能 `undo_plan`**：它们不在 Studio 撤销栈里，反向添加会丢掉原行的来源、理由等字段。批准对话框写明“直接保存，对之后识别和校对的所有工程生效，不能用撤销”；计划里保留修改前的内容，需要时再提一个反向计划。
8. **别名的后果写在三处**：工具说明、计划里每条别名的警告、批准对话框——确认的别名（from≠to）会把识别结果和字幕里所有这段文字按字面替换（不看词边界，出现在别的词里也会被换）；from=to 只是识别提示。超过录音文件识别热词上限（含中文等字符 15 个字、英文 8 个词）的词也给出警告。批准对话框显示被修改或删除那一行原来的来源与理由，用户整理过的条目一眼能看出来。词条文字全部按纯文本显示和返回。

## 影响

- 代码：`local_mcp/mcp_clients.py`（进程识别、读回核对、写入记录、Claude Code 位置、状态文字）、`local_mcp/mcp_glossary.py`（新）、`mcp_bridge.py`（三个 op、术语库计划的权限、新鲜度与保存、套用后刷新术语库页）、`mcp_approval.py`、`mcp_stdio.py`（工具从 15 个变成 18 个）、`mcp_common.py`（`allow_glossary`）、`app/application_settings_ui.py`。
- 用户数据契约：设置 `mcp` 键多一个可选字段；新增兔白自己的记录文件 `mcp/clients.json`；术语库文件格式不变（只经现有写入函数）；工程格式不变。
- Claude Desktop 用户要关掉 Claude（会结束其中正在运行的 Code 会话）才能写入；这是 Claude 现在的行为决定的。
