# 自愿且可永久关闭的开发者支持入口

## Goal
在真实主窗口检查更新左侧加入克制的「支持我！」入口，复用桌面弹窗、主题、多语言与用户级配置，明确确认后永久隐藏。

## Non-goals
不接支付 API/遥测、不自动访问网站、不改权限/识别/工程契约、不加恢复或提醒入口、不发布 Release、不改无关 UI。

## Acceptance criteria
- 初次/旧配置显示相邻小按钮；窄窗、三语言和现有主题不挤压品牌或导航。
- 支持窗口只有三段短文、两个固定 HTTPS 渠道和关闭/永久关闭操作；普通关闭与 Esc 不改配置；重复点击不堆叠。
- 一次确认，取消默认焦点；Esc/关闭/取消回到支持窗口；确认并保存成功后关闭相关窗口并收拢工具栏。
- 用户级永久状态在重启、重建窗口、语言/主题/工程/Studio 切换后保留；不覆盖其他配置；保存失败不假报成功。
- 固定 URL 用系统浏览器打开，失败有短提示；无自动请求或赞助成功状态。
- 新增文字中文/English/日本語完整；真实 quick_start 主程序 headed 验证和相关自动化回归，证据在 tmp。

## Current state
源码实现与本轮验收完成。已检查 MainWindow._header/_refresh_header_density、SpringDialog/DialogSurface、QMessageBox、i18n bind_text/refresh_application、runtime JSON 与主题 QSettings。工作区有大量既有修改；使用独立临时 Git index，在本地 `codex/support-entry` 先保存受影响文件的任务前基线，再提交本轮差分，原分支/index未动。实现里程碑 `ba72e8eed4ed1b88605fd05b255c026eac034e0d`。

## Tasks
- [x] 定位现有架构与隔离验证入口。
- [x] 实现用户级状态、窗口及工具栏集成、三语文案。
- [x] 验证持久化/异常/取消/布局，真实入口 headed 验证。
- [x] 更新状态和架构，逐条验收并提交。

## Verification strategy
使用现有 TWOBYTEASR_TEST_ROOT 隔离 QSettings/文件与工程；offscreen 定向测试；quick_start.main 正常入口、私有 Windows desktop、实际 QWidget/QWindow 事件和原生截图；三语×现有主题、窄窗及实际 DPR 检查。外链只拦截 QDesktopServices 参数，不请求付款网站。

## Decisions
- 复用主题已经使用的 QSettings("2ByteASR", "2ByteASR")，单键 `ui/support_entry_hidden`，缺省 false，不与版本号或工程绑定。单键写入避免 stale runtime JSON/识别方案回写覆盖，也避免重置其他配置。sync/status/readback 成功后才隐藏。
- 复用 SpringDialog + DialogSurface，无新增 UI 依赖，无主动动画；QDesktopServices.openUrl(QUrl) 打开固定 HTTPS。

## Findings
- 现有工具栏使用固定 1050px 紧凑阈值；新增按钮需要按实际翻译宽度决定紧凑导航，不能只继续硬编码阈值。
- 当前 .venv/.venv-main 可用；文档较早「无 venv」已被 2026-09-30 VERIFICATION 更正。

## Progress
- 2026-09-30：完成入口走读与本计划，尚未实施/验证。
- 实现里程碑：16 项 support 定向测试、17 项既有 i18n、4 项既有主题回归通过。真实 quick_start 175%（DPR 1.75）172 项 + 重启 3 项通过，证据 `tmp/support-entry/headed-3/`。250% 及弹窗热切换追加验证进行中。
- 首轮 `.venv` pytest tmp 目录 ACL 错误，改用既有 `.venv-main` 后通过；首轮 headed 沙箱 IPC 不可用，改在获准的私有 Windows desktop 正常权限运行。真实启动发现 fa5r 不在现有字体集，已改成 fa5s.heart 并经正常启动验证。
- agy 未登录且沙箱日志不可写，未重试/重登；依技能回退为助手直接检查真实截图。中文/英文/日文深葡萄紫支持与确认窗口可读、无裁切；更大缩放仍在验。
- 最终 250%（实际 DPR 2.5000000025）178 项 + 新进程重启 3 项通过，`tmp/support-entry/headed-250/`；额外检查打开中的支持弹窗实时翻译和换主题。直接复核三语深葡萄紫弹窗/确认与900宽度原生截图，新增控件无裁切。现有主题和i18n测试的原有警告（timer disconnect、无效转义）保留，不扩大修复范围。

## Acceptance evidence
1. 缺键默认显示，支持入口与更新之间固定10逻辑像素，三语下900/1100/1440工具栏含品牌与导航几何不相交；support与update同档小型高度。隐藏后布局不保留该widget空位。
2. 15组语言/主题支持窗口及确认窗口真实布局通过；两个实际按钮拦截结果精确为 `https://paypal.me/2byte314`、`https://afdian.com/a/2byteasr`；启动/打开窗口前调用计数为零。
3. 单元测试覆盖关闭按钮、Esc、标题关闭；确认覆盖取消/Esc/标题关闭/窗口关闭/Enter默认取消，配置键未写入，回到支持窗口；重复点击保持同一实例。
4. 确认成功后立即隐藏并关闭窗口，新进程重新加载同一隔离用户配置仍隐藏；语言/主题、两个真实保存工程切换、Studio往返通过。默认runtime JSON合并和陈旧识别快照保存不覆盖QSettings键。
5. 仅写一个QSettings键；其他QSettings项和runtime JSON字节不变；主程序识别配置、worker引用保持；更新/工坊/设置/Studio入口保持可用。没有新增恢复项。
6. 实际175%与250%下三语×五主题、长文案换行与确认默认焦点通过；原生截图留在对应证据目录。未更改系统缩放，使用进程级Qt缩放并记录实际DPR。
7. 单测使用目录占据INI路径触发真实QSettings写入失败，缓存false回滚；主程序注入保存失败/浏览器false检查真实错误弹窗，失败后支持窗口及按钮保留且程序继续运行；浏览器抛异常也有单测。

## Reproduction
- `.venv-main/Scripts/python.exe scripts/run_isolated_tests.py tests/test_support_entry.py -q`：16 passed。
- 以同一 runner 分进程运行 `tests/test_ui_localization.py`：17 passed；`tests/test_theme_manager.py`：4 passed。
- `.venv-main/Scripts/python.exe scripts/verify_support_entry_headed.py --output tmp/<全新目录>`：正常源码启动、私有桌面，主机175%实际DPR1.75。
- 上一命令增加 `--scale 1.42857143`：本机实际250%，完整验收并自动退出/重启。Windows命名管道需正常桌面权限；不接触正式用户配置。

## Remaining limits
- EXE/Setup未重建，当前日常EXE尚不含此入口；未执行安装升级，但键与版本无关且设置保留路径沿用原架构。
- 外链只验证系统浏览器调用及精确地址，未实际访问支付主页、未付款，也无支付成功断言。
- 未启动真实长识别任务或并发播放；验证了现有识别配置/worker引用不变和实际工程/Studio往返。任务模块不被新代码调用。
- agy外部评审未完成；本地原生截图已由助手直接复核，未代签用户审美。

## Blockers
无。
