# 2026-10-16 首页「匹配文稿」英文真实窗口验收（Qwen3-ASR + Qwen3-ForcedAligner）

## 一句话

接着[匹配失败没有提示](../completed/2026-10-16-script-match-silent-failure.md)：已有的真实窗口验收只测中文（只跑 FireRed），英文、日语文稿走的 Qwen3-ASR 听写 + Qwen3-ForcedAligner 计时路线在打包版里从没跑过。本轮给 `ui-polish` 验收加一个按环境变量选的英文（也可选日语）情形，先在源码上真实窗口跑通，再看有没有可用的打包候选来跑 `--exe`。

## Goal

- `ui-polish` 验收的首页匹配步骤能按 `TWOBYTEASR_UI_POLISH_MATCH_LANGUAGE=en|ja` 选语言：在对话框里选「英语」/「日语」，读入对应文稿，点开始（调用 `dialog._begin()`）。
- 失败时记下对话框状态栏文字和「复制错误详情」复制出的全文，并截图，而不是只写“超时”。
- 成功时检查：工作台打开、每行文稿一条字幕且文字不变；`generation_metadata.script_match.timestamp_source == 'Qwen3-ASR 1.7B + Qwen3-ForcedAligner 0.6B'`；工程语言 en；覆盖率；字幕不重叠；有朗读时间表时，每句开头落在朗读位置附近。
- 运行脚本能用 Windows 自带语音（Zira）把英文文稿合成成测试音频，并记下每句的真实位置。

## Non-goals

- 不改匹配算法、模型、工程格式，也不改 `home_script_match.py`。
- 不在本轮打包或换日常版（需要用户同意）。
- 日语：本机没有日语系统语音，只保证能选 `ja` 并给自己的音频/文稿；不在本轮实跑。

## Acceptance criteria

1. 不设语言时，首页匹配步骤和以前完全一样（中文文稿、FireRed、原有 4 项检查）。
2. `--match-language en` 的源码运行在私有桌面上全部检查通过，有对话框与工作台截图。
3. 失败路径能记下状态栏文字与复制的错误全文（用脚本里的说明 + 代码核对；真实失败截图已在上一轮）。
4. 有打包候选时用 `--exe` 再跑一次；没有时写清楚需要什么。
5. 记下打包运行时加载 Qwen3-ASR 是否遇到 WinError 1455（页面文件太小）。

## Current state（2026-10-16）

- `twobyteasr/acceptance/ui_polish_audit.py` 的 `step_home_match` 只填中文 `HOME_SCRIPT`，语言自动判为 zh，只跑 FireRed；`timestamp_model_ready()` 也只按中文查。
- `scripts/verify_ui_polish_headed.py` 能链接模型（含两个 Qwen 文件夹）、借真实运行环境（`--main-runtime`）、传 `--media`。
- 日常版 `dist/2ByteASR` = 0.7.3 发布版（2026-10-15 15:57 构建，平铺目录），不含 2026-10-16 的失败提示修复，也不含本轮的验收改动；没有更新的打包候选。

## Tasks

- [x] 写本计划
- [x] `ui_polish_audit.py`：按环境变量选语言、读文稿、失败记录、英文检查
- [x] `verify_ui_polish_headed.py`：`--match-language`、`--match-script`、`--speak`（合成音频 + 每句位置）
- [x] 英文文稿放进 `tests/fixtures/`
- [x] 源码运行（私有桌面、隔离数据、模型只读链接）：英文、中文默认、故意失败各一次
- [ ] 打包候选 `--exe`：现有候选不含本轮验收改动，平铺版移植已备好（见 Findings），构建需同意
- [x] 更新当前状态；计划留在 active 等打包运行

## 怎么跑

源码（`.venv-main` 运行）：

```
python -X utf8 scripts/verify_ui_polish_headed.py --output tmp/<新文件夹> --models models --main-python .venv-main/Scripts/python.exe --moss-python .venv-moss/Scripts/python.exe --match-language en --speak "Microsoft Zira Desktop"
```

打包候选：把 `--main-python` 换成 `--main-runtime .venv-main/Scripts/python.exe`，并加 `--exe <候选>\2ByteASR.exe`。日语：本机没有日语系统语音，用 `--match-language ja --match-script <文稿> --media <音频>`。

## Findings

- **源码真实窗口，英文通过**（私有桌面、隔离数据、模型只读链接、退出后链接已删）：Zira 朗读 40 句、185 秒。两次运行（`tmp/home-match-en-20261016/src-r1`、最终代码 `src-r2`）都是 34/34、程序正常退出。首页匹配从点开始到工作台打开 66–69 秒（含 Qwen3-ASR 载入）；状态栏依次显示“Qwen3-ASR 1.7B 正在听写” → “Qwen3-ForcedAligner 0.6B 正在生成字词时间” → “按字级时间对齐文稿”；工作台 40 句、文字与文稿一致、`timestamp_source` = `Qwen3-ASR 1.7B + Qwen3-ForcedAligner 0.6B`、语言 en、覆盖 98.3%、0 句待检查、无重叠。每句开头离朗读位置最多 0.13 秒；结尾比合成片段早 0.62–0.84 秒，是 Windows 合成语音片段末尾自带的静音（上一轮也见过），检查按“早 1.2 秒到晚 0.5 秒”放行。
- **中文默认不变**：不设语言、用上一轮的 `tmp/ui-polish-a5df77/script_demo.wav`，30/30（与 10 月 14 日相同），只跑 FireRed，36.8 秒（`src-zh-r1`）。
- **失败记录**：给英文情形一个 0.02 秒的 WAV（`src-fail-r1`），3 秒内记下状态栏“匹配没有完成：素材里没有可用的音频”、点「复制错误详情」后按钮变“已复制”、剪贴板是完整调用栈，有失败前后两张截图，然后关掉对话框继续；不再等到 10 分钟期限。这次运行按预期判为不通过（“工作台打开”一项失败）。
- **打包版还没跑**：日常 `dist/2ByteASR` 是 0.7.3。另一会话 12:15 建好候选 `tmp/daily-20261016-script-match/build-r1`（日常 + 失败提示修复，未换入），但里面的验收模块仍是 0.7.3 的中文版，跑不了英文情形。本轮改动已按日常构建的做法移植成平铺版：`tmp/home-match-en-20261016/flat-port/twobyteasr/ui_polish_audit.py`（`port_audit_flat.py` 生成；0.7.3 副本 + 三方合并，只有本轮 131 行，无冲突，相对导入都能在该候选的源码里找到）。加进候选重建后即可跑 `--exe`。
- **WinError 1455（页面文件太小）**：打包运行没跑，所以没有观测。本机内存 63 GB、虚拟内存上限 99 GB（系统管理页面文件 36 GB），0.7.3 加载 Qwen3-ASR 约要 14.5 GB，在这台电脑上无论源码或打包都不会遇到 1455；要复现需人为压低提交上限（例如用作业对象限制进程内存）或换一台页面文件小的电脑。
- 旁注：所有工作台截图（包括原有的范例工程）预览区都是黑底、字幕框里没字——`widget.grab()` 抓不到 mpv 画面与字幕叠加层，与本轮无关，没有深查。
- 用户资料：四次运行前后 `%LOCALAPPDATA%\2ByteASR`（不含 cache、models）清单完全相同；没有残留进程。`tests/test_package_layout.py` 8/8。

## Decisions

- 一次运行只测一种语言：环境变量不设时保持中文原样，设了就只跑那种语言的首页匹配。
- 英文文稿作为测试数据放在 `tests/fixtures/script_match_en_narration.txt`（40 句，约 3 分钟），音频每次由运行脚本用系统语音现场合成，不入库。

## Blockers

- 打包版运行需要一个包含本轮验收改动的候选版（例如把平铺版移植加进 `daily-20261016-script-match` 再建一次）；构建候选或换日常版需要用户同意。

## Progress

- 2026-10-16：读现有验收、对话框、上一轮英文实跑脚本（`tmp/script-match-en-20261016/`）；确认日常版是 0.7.3，没有更新的候选。
- 2026-10-16：改 `twobyteasr/acceptance/ui_polish_audit.py`（`home_match_language`，与中文共用 `show_home`；对 0.7.3 的旧对话框也能跑：状态栏按对象名找，没有 `_start` / `_copy_error` 就跳过对应部分）与 `scripts/verify_ui_polish_headed.py`（`--match-language`、`--match-script`、`--speak`，`--timeout` 默认随语言变为 1500 秒）；新增 `tests/fixtures/script_match_en_narration.txt`。
- 2026-10-16：源码真实窗口：英文 34/34 两次、中文默认 30/30、故意失败一次（见 Findings）。发现另一会话的候选 `daily-20261016-script-match` 不含本轮验收改动；备好平铺版移植，构建要等同意。
- 2026-10-16：打包那边的会话确认：用户同意把失败提示修复打包进日常，候选只含那一项（验收模块仍是 0.7.3 的），由该会话跑中文 `ui-polish --exe` 并换入；本轮不另建候选。英文 `--exe` 运行留到之后某个候选带上 `flat-port/twobyteasr/ui_polish_audit.py` 时再跑。
