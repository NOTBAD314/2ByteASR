# 工程字幕隔离、日常入口与测试安装包

## Goal
修复用户在本轮新版EXE中观察到的其它工程字幕进入当前视频层的问题。源码和冻结入口证明隔离后，提升日常入口并制作可给外部测试者安装的Setup。

## Non-goals
不改用户工程/配置、识别schema或工程格式；不丢弃已有未提交工作，不新增模型请求，不把全项目开放问题包装成正式稳定版发布。

## Acceptance criteria
- 用户截图对应链路有代码/运行证据，修复前能复现相关隔离失败，修复后无旧字幕轨或晚到像素。
- A→B→空白/无字幕工程→A、相同媒体不同工程、重复/复制工程身份、关闭重开与快速切换均检查；源码/EXE实际mpv像素与文本归属一致。
- 前轮采用、改字、缩放、保存重开和生产导出回归；Build Truth核对最终应用。
- 日常根入口确实转交新版，旧完整包保留可恢复，不杀用户进程。
- Setup包含当前冻结Studio/renderer和必要运行资源，不含个人设置、令牌、工程、媒体或日志；版本和校验和明确。
- 在隔离目录实际安装、启动、核心工作流、卸载/保留用户文件验收，给出测试者说明及仍开放的限制。

## Current state
入口0efd2b3，源码基线及既有diff保存tmp/project-isolation-20260927/baseline。用户确认发生于刚交付的candidate-theme-usability-20260927，而非旧日常。

## Tasks
- [x] 复现与隔离修复、针对性测试。
- [x] 源码真实窗口回归及最终EXE冻结验证。
- [x] 保留旧包并提升日常入口，验证实际身份。
- [x] 净化Setup构建、安装/运行/卸载验收及交付。
- [x] 文档与增量提交。

## Verification strategy
用户工程只读复制到tmp，运行只操作副本；无用户配置隔离根+私有桌面。新增明确字幕指纹的合成工程制造跨工程延迟/同源/同id情况。回归按Qt文件独立offscreen进程，最终真实EXE和安装后的路径直接启动审计。安装测试禁止创建真实桌面/开始菜单快捷方式，不运行模型安装或远端服务。

## Findings
已有mpv --sub-auto=no及subtitle binding epoch机制，不能以旧修复报告代替本次定位。安装器当前只打包源码/启动器，尚未把已验证冻结Studio作为交付真源，需要收敛构建入口。

用户截图的“利用格挡对敌人进行反牵制”精确属于未眠野PV_版本1的186933–189235ms；大饭包黑白狼王38.133秒处为字幕间隙。原应用日志显示GUI active overlay集合为空但mpv slot1 visible=true。CaptionBoundaryPublisher直接发布native像素，不经过GUI集合；原force remove仍因集合为空提前返回，stop/loadfile也不会移除overlay。修复先关闭发布者/scene/cache/worker，再强制清理全部保留slot；ASS actor按工程会话清缓存，防复制同id复用。

旧方法回放source-baseline-r2在真实mpv保留OLD PROJECT A覆盖B视频，明确失败；source-fixed48项通过，含10次合成切换、空白、同媒体/同id、实际用户副本A/B重复两轮。实际B-native截图在38.133秒无旧字幕；Qt window.grab不能捕获native子窗口，视频证据以mpv native截图为准。新增边界/缓存10项+mpv20项+字幕绑定5项通过。最初两个新测试探针缺media/import错误已修正，失败原日志保留。

## Decisions
用户已明确授权修复后提升日常入口与生成Setup，无需重复确认。按测试版交付，缓存/模型依赖和外部供应商限制明确。

## Progress
2026-09-27：读取规则和现状；用户确认新EXE；保存本轮入口基线，检查播放器/ASS与现有安装器。

2026-09-27 里程碑一：源码根因、修复前native像素复现、修复后48项真实窗口与35项定向单测通过。开始冻结0.2.6-test.1、独立完整Setup，并明确不将无开发环境启动验证等同于真实另一台机器或模型推理验收。

## Blockers
暂无。

2026-09-27 里程碑二：首个完整EXE与源码各48项工程隔离、各67项普通主题UI回归；根日常入口67项、安装目录空profile/仅系统PATH的46项通过，16262载荷文件全哈希一致。进一步审查发现 ASS 已出队但尚未进入 _compile 的旧请求可在关闭后取得新 epoch；新增受控并发测试先复现错误 ORIGINAL ONLY，然后把会话身份绑定到 submit/dequeue 并撤销未执行队列。将重建最终r2载荷与Setup，不以中间包代替最终验收。初次安装审计输出不在工作目录/tmp被探针拒绝，已保留失败并用正确隔离目录重验，非产品启动故障。

最终源码重验捕获第二条真实像素路径：B绿画面出现PROJECT A OWN，直接发布的洋红反例已消失。AdvancedLiveCanvas继承QLabel.clear只清显示pixmap，内部_source/_snapshot仍保留，同cue id在多轨前景提升时重新采用。新增clear回归先失败后通过；clear现清完整视觉状态并作废图层generation，工程关闭尾部作废LIVE异步job。加强审计显式保留A画布源，检查hub物理slot与源清空、B无旧洋红像素/无旧snapshot及每次切换的canvas文本归属；source-final-r3共61项通过。最终定向测试12项（新增画布/ASS/边界）+既有actor2项+mpv20项+绑定5项。中间source-final失败保留，不按单次通过认定隔离完成。

## Final verification and delivery

全部验收项完成。最终r3源码/冻结EXE各61项加强工程隔离通过；源码、根日常入口、安装后的EXE各67项普通主题工作流通过（49采用/精修/真实缩放移动/编辑 + 18新进程重开/播放/生产导出）。安装后的独立工作目录、空profile、仅Windows系统PATH另59项隔离检查通过；无新供应商请求、不代表实际其它电脑或模型推理验证。三个最终生产影片完整FFmpeg解码exit0，直接查看实际B的38.133s原生截图和安装版字幕导出帧。

39项定向单测通过；不是全仓suite。最终Build Truth：876输入/865原文件/462编译模块/1spec/7主题资源，差异0。最终SourceSHA `2fe254a5a100e628e03ae0f8afd5dd8aa05490f97d6b14580fa7e226f3d7837a`；EXE SHA `6d94dae4cac0dbc0668a699f00ab15c37d5b1fd8a238edd970196113a16d06a3`。版本0.2.6-test.1/testing，PE0.2.6.1。日常根EXE实测身份为dist/2ByteASR/2ByteASR.exe；原完整包保留dist/daily-before-0.2.6-test.1-20260927/2ByteASR，中间版本独立保留。

最终Setup `dist/2ByteASR-Setup-0.2.6-test.1.exe`，558380997字节（约533MiB），SHA256 `4935816f0f7d7a2ec5d427354d6c19baff86bd4feb27b145ac5395e0269dd31a`。签名状态NotSigned。实际新安装/覆盖安装/卸载均exit0；安装目录与日常目录的16262载荷文件各逐SHA核对全一致。升级及卸载前后5类自建哨兵（设置、词库、模型、工程、外部用户配置）逐字节保留，程序EXE和独立审计卸载注册项已清除。最终构建采用硬链接净化暂存，运行测试产生的日志/renderer缓存不进入Setup；Python/Qt、mpv、FFmpeg、Node和Chromium完整携带。模型不内置，通过模型工坊首次联网配置；外部服务使用测试者自己的配置。

测试说明、.sha256与验收摘要位于dist。证据集中tmp/project-isolation-20260927；原两个用户工程与最初只读副本最终逐字节相同。首次Inno编译因动态AppId要求UsePreviousLanguage=no失败，修正后最终编译/安装/升级/卸载完整重验；初次主题命令误指目录而非theme.json的失败同样保留。

核心里程碑提交dc70fee/d3acfde/94233ee；入口已脏的settings、acceptance dispatcher、spec与既有文档仅追加本轮改动，完整增量另存tmp/project-isolation-20260927/incremental.patch，不把他人未提交工作混入里程碑。前两次构建和安装器移入明确中间目录，不作为最终交付。
