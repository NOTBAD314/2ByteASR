# 2026-10-18 换 AI 服务后模型下拉只列新服务的模型

## Goal

修 2026-10-18 加 Claude 时记下的已知问题：「应用设置 → AI 智能断句设置」里换“AI 服务”（如阿里云百炼 → Claude API / xAI / DeepSeek / Gemini），“模型”框的值会换成新服务的默认模型，点开下拉却仍是上一家的选项（如 `qwen3.7-…`），要按「刷新模型」才换；选了旧选项会把别家的模型名写进这个服务。

## Non-goals

- 不改设置格式、服务档案格式与模型目录内容；不新增联网（换服务时不读模型列表）。
- 不处理“直接打开设置页时已下线模型仍被列出”这一既有问题（`llm_config` 的模型目录与解析没有排除下线模型），记入已知问题。
- 不打包进日常、不发布（等用户同意）。

## Acceptance criteria

- 换服务后，下拉选项直接来自新服务的 `service_model_catalog`，不留上一家的模型；这个服务保存过的自定义模型仍可选；不启动模型发现。
- 新单元测试覆盖换服务后的下拉选项；`tests/test_ai_model_selection_persistence.py`、`tests/test_claude_messages.py`、`tests/test_p63_theme_highlight_providers.py` 等相关测试与改前副本对照没有新增失败。
- 私有桌面真实窗口（葡萄夜幕、暖色）：换服务后点开的下拉列出新服务的模型。
- 工作台「AI 字幕设计」服务商切换检查同样的行为，有问题就同样修。

## Current state

完成，源码，本地分支 `claude/model-dropdown-20261018`，未打包、不在日常。

## Tasks

- [x] `EndpointEditor._load_service_models`：换服务、套用方案时按新服务目录重建选项
- [x] 新测试 `tests/test_endpoint_service_switch_models.py`
- [x] 相关测试与改前副本对照
- [x] 真实窗口检查（`claude_service_audit` 加换服务与下拉检查；两种主题）
- [x] KNOWN_ISSUES、现状、近期变化

## Findings

- 设置页的模型框只在打开时按当前服务填一次选项；`_service_changed` 换服务时只改了框里的文字。选项只在「刷新模型」成功或 CLI 检测到模型时才重建。
- 套用识别方案（`restore_profile_values`）换服务时也一样只改文字。
- 工作台「AI 字幕设计」（`studio_ai_flow._ai_design_provider_changed`）、术语整理、高光片段的服务切换本来就清空再按新服务填，没有这个问题。真实窗口里工作台从百炼换到 DeepSeek、Claude 也只列各自的模型。
- 设置页的下拉弹窗每次打开时按模型框当前的选项重建，所以只要换掉模型框的选项即可。
- 既有问题（改前改后一样）：服务档案里存着已下线的 `deepseek-v4-flash-vision-exp` 时，直接打开设置页仍列出并选中它，运行时 `resolved_service_values` 也返回它；`test_retired_saved_model_shows_warning_and_never_selected`、`test_runtime_never_resolves_retired_model` 因此失败。已记入已知问题。

## Decisions

- 选项 = `service_model_catalog(设置, 新服务)`，去掉已下线模型；要选的模型（服务档案里存的，或目录第一项）不在目录里时放到第一项，保证自定义模型可选。
- 要选的模型已下线时改选目录第一项，靠已有的“此前选择的模型已不可用”提示告诉用户，和提示文字说的“编辑器回落默认”一致。
- 没有默认模型的服务（Grok 账号、Codex CLI、Antigravity）不选任何项，框里显示“默认模型”，表示用 CLI 自己的默认模型。
- 重建时保存并恢复模型框原来的信号屏蔽状态（套用方案时外层已屏蔽信号，不能中途打开）。

## Blockers

- 无。打包进日常需要用户同意。日常里的设置页还在 `twobyteasr/ui.py`（平铺版），移植时要把同样的改动写进那里。

## Verification

- 新测试 6 项：换到 Claude、xAI、DeepSeek、Gemini、OpenAI、Antigravity、Grok 账号、自定义、百炼后选项与弹窗都等于新服务目录（非百炼不含 `qwen`），选中值等于新服务的默认，模型发现计时器没启动、发现线程没创建；Claude 三个模型；xAI 保存过的自定义模型换走再换回仍可选；Grok 账号显示“默认模型”；已下线模型不列出并显示提示；套用方案时换列表不发信号、之后信号恢复。改前副本上 6 项全部失败。
- 相关测试 11 个档逐个运行：改后失败 3 项（上面两项下线模型测试与 `test_p8c_r31_human_path::test_environment_probe_missing_returns_structured_failure`），改前副本失败的这 3 项完全相同，没有新增失败。
- 私有桌面真实窗口（源码运行、隔离数据、本机替身服务、自动读取模型列表关闭，`scripts/verify_claude_service_headed.py --theme grape|warm`）：葡萄夜幕、暖色各 23 项通过。新增 9 项：设置页依次换到百炼、Claude、xAI、DeepSeek、Gemini、Claude，每次点开下拉截图，列出的都是该服务自己的模型；工作台 AI 设计换到百炼、DeepSeek、Claude 也只列各自的模型。原有 14 项照旧通过。运行前后真实用户资料目录的文件列表没有变化。

## Progress

- 2026-10-18 上午：基于共享工作区快照（`e14c8111`）修改；测试、真实窗口两种主题检查通过；文档更新。
