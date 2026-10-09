# 2026-10-09：整体性能检查与瓶颈修复

日期：2026-10-09。用户要求重新整体检查兔白字幕的性能，直接修复确认的瓶颈，并用同素材前后对比证明改善。

## Goal
找出启动、打开工程、Studio 日常操作、识别后处理与长时间使用中用户最容易感受到的等待和资源浪费，修复有量测依据的瓶颈，保留功能、识别质量和数据正确性。

## Non-goals
不重设计界面，不改产品网页；不靠关闭功能、降低字幕精度、破坏字级时间或说话人分轨换速度；不改用户数据契约（Recognition schema、`.2byteproj`、settings）；不动 `reports/`、用户工程、`%LOCALAPPDATA%\2ByteASR`。

## Acceptance criteria
- 每个修复都有修改前原始量测，修改后用同一素材、同一脚本、同样冷/暖缓存条件复测。
- 区分已确认改善与推测；无法在本机实测的部分明确注明。
- 涉及的功能有回归测试；UI 相关改动在真实窗口跑过。
- 缓存/临时文件清理分清可再生数据、用户工程和模型。
- 后台任务的取消、切换工程、关闭窗口不会把旧结果写回。
- 更新现状、近期变化、相关架构文档；文档目录 build/check 通过；只提交本轮增量。

## Current state
两批修订已完成；第一批与已改未验证部分已按用户要求装进日常入口（`releases/local-perf-daily-20261009`，未跑真实 EXE 验收）。素材：`tmp/cover-edit-performance-20261009/headed-final-current/project.2byteproj`（194 条、1 小时 FLV 工程只读副本）及 H 盘原始 FLV；量测脚本与输出在 `tmp/perf-overhaul-20261009/`（`tools/perf_audit.py` 经 `perf_entry.py` 挂到正常入口，不改产品代码）。每个被改文件的改前副本在 `orig-files/`，`tools/swap.sh orig|mine` 用于同脚本前后对照。

## Tasks
- [x] T1 基线：启动、打开工程、Studio 操作、资源回收的原始量测（headed-b1、headed-bp 带 cProfile）
- [x] T2 分析热点，按用户可感知程度排序
- [ ] T3 修复确认的瓶颈（逐项提交）——进行中
- [ ] T4 同条件复测与回归测试、真实窗口验证
- [ ] T5 文档与收尾

## Verification strategy
Qt 测试逐文件 offscreen；GUI 量测走正常入口 + `TWOBYTEASR_TEST_ROOT` 隔离 + 私有 Windows 桌面。前后对比使用同脚本、同输入、同一份暖配置快照（`warm-profile`），并把首次运行（全新配置）单列，避免把暖缓存当成改善。

## Findings
- 量测脚本最初入口缺 `__main__` 保护，spawn 子进程重跑整个程序，首轮基线作废（headed-r1-invalid-respawn）。
- 全新隔离配置首次启动多约 5 秒来自 qtawesome 往隔离 LOCALAPPDATA 安装图标字体，真实用户只发生一次，不计入。
- 打开工程会自动开始播放（2026-09-01 起的既有行为），量测重开后需手动暂停，不属于性能问题。
- 字体扫描每次启动整份读取 397 个字体（793.6MB）。
- Studio 每 3 秒为素材在线检查 spawn 一个新 Python 进程（~140ms/次），检查后无条件整张重绘时间轴。
- 点选/拖动时同步构建视觉快照，StyleRecipe 每份快照验证 5 次、反复深拷贝视觉图（4.7ms/份；多选 23 条按下 133–195ms）。
- 启动时主窗口树被语言套用走 5 遍（嵌套 retranslate_ui、refresh_application 前后各一次、显示后再一次），模型工坊/历史页刷新重复。
- 全局主题事件过滤每个事件构造 2–3 次 QEvent.Type 枚举。
- 播放时每帧整张重绘时间轴（11–15ms），其中路径 resolve/stat、代理状态检查每帧多次；波形包络因可视窗口平移每帧重建。
- 关闭工程泄漏：CaptionScene / PlaybackCaptionCache / CaptionPixelCache 只 close 不删除，每次重开留下整份旧工程（4 次循环残留 12 个 SubtitleProject、RSS +132MB、句柄 +47）。卸载回调会在旧工程清空前新建 CaptionScene，由 `project` setter 关闭，同样只 close。
- 未处理：模型目录扫描（启动 9 次、回首页 2 次），涉及他人未提交的 model_workshop 改动及安装/移除失效点；Qt 全局样式表套用（~1.7s）、Windows 字体回退库初始化（~1.4s）属界面/系统层。
- 23 个相关测试文件的既有失败在改前代码逐项相同，非本轮引入。

## Decisions
- 量测不改产品代码：用包装入口挂审计；测试/基线代码放 tmp。
- 素材检查保留进程隔离（网络路径卡死可强杀），只把进程改为可复用并 60 秒空闲自退；超时/取消/协议错误即丢弃。
- 样式配方缓存键用 repr（保序、区分 tuple/bool），marshal 给每个调用者私有副本。
- 语言套用只做可证明等价的去重；跳过启动时整体刷新会影响 Studio 的 retranslate_ui 状态，未做。
- 时间轴“平移旧画面只补新条带”属于 4400 行组件深度改写，暂不做。

## Blockers
无。

## Progress
- 第一里程碑 29ea42a4：字体只读表头（793.6MB→8.0MB，397 路径结果逐字段一致）；素材检查常驻进程（~140ms→~0.3ms/次，父进程硬退出时子进程立即退出）；状态未变不重绘；StyleRecipe 验证缓存（快照 4.7→1.0ms，60 份稳定哈希不变，84 份配方语料新旧一致）。离屏暖启动 3.43–3.58s→3.23–3.31s。
- 日常入口：按用户要求在第二批验证完成前打包装入；Build Truth 1146/601/8 零差异；未跑真实 EXE 验收。
- 第二里程碑：语言套用去重、主题事件过滤、播放路径 resolve/代理检查缓存（250ms）、关闭工程释放字幕场景缓存。泄漏诊断（6 次开关）：CaptionScene 13 个全部释放，句柄 1162→1159（原 +47），不再残留旧工程。
