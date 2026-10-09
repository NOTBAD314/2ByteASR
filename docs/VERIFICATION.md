# 验证方法与测试约定

## 怎样才算“检查过了”

自动测试能发现程序规则出错；真实窗口检查能判断操作和画面；人工听审才能判断台词、说话人和自然断句是否符合录音。三者不能互相替代。程序有结果，也可能是在线步骤失败后用了备用办法。

检查记录应说明：哪天、哪个版本、检查了什么、实际结果、哪些没做。源码测试通过后，打包程序和原日常入口仍要分别检查。当前结论与未完成条件看[当前状态](PROJECT_STATE.md)和[待办](TASKS.md)。

本机最近已有主运行环境和 MOSS 运行环境的记录；下方早期“没有环境”的描述不代表这台电脑现在的情况。新机器仍需按对应准备方法配置。本文保留历史命令与结果，需要按日期选择。

本轮文档整理用 `python -X utf8 scripts/document_library.py check` 检查目录、生成结果和入口链接，并实际检查本地检索页；不据此宣称产品功能重新验收。

## 精确检查方法与历次边界

## 2026-10-09 窗口、字幕列表校对与日常合并

`verify_window_proofread_headed.py --project <只读工程> --seek-cache <含v2的缓存根> --output <全新tmp> [--exe <程序>] [--scenario window-proofread|compact-overlap]`走正常MainWindow、私有Windows桌面与独立配置。窗口三态/五恢复路径/每路径三次，核对Qt/Win32几何、主动普通窗口；点击可见AI入口，用真实未保存正文匹配、应用保存、返回与撤销。compact-overlap复用前轮43门，包含实际交接、字面排列、手工位置、播放、保存/SRT/ASS与批量样式撤销。

源码、冻结候选、原根入口分别核对；原入口必须bridge等真实GUI自然exit0，不能用launcher先退出证明成功。原始失败样本、源时长异步刷新诊断及最终结果在`tmp/window-proofread-daily-20261009`，小证据在交付evidence目录。封面/编辑用已有缓存、332600ms可见字幕场景；计时与批量/冷缓存/长时拖动分开。

21个全部通过测试文件151项；额外current_glossary_reproofread夹具3失败在保存基线服务同样复现（缺假provider.timeout_policy），不称全仓通过。冻结compact有multiprocessing已关闭对象退出警告，43门、gui_shutdown与exit0单独记录。自然175%屏幕和原生系统恢复消息未替代真实任务栏点击、其他DPI/多屏。详见[本轮计划](exec-plans/completed/2026-10-09-window-proofread-daily.md)。

## 2026-10-09 当前截图与字幕编辑性能

`scripts/verify_cover_edit_headed.py --project <只读工程> --seek-cache <既有代理目录> --output <全新仓库tmp目录> [--exe <实际EXE>] [--scope current|all]` 在私有Windows桌面走正常入口。复制194条真实工程、硬链接缓存到隔离目录，以QTest提交文字与样式，检查位置命令的撤销/重做，点击“当前截图”，核对330740ms原生预览和封面实际像素，再检查带字幕帧。结果须含 passed、gui_shutdown、exit_code=0 和 original_unchanged；计时不混入cProfile样本。当前位置命令耗时不代表长时间鼠标拖动的每帧耗时，当前与全部样式范围必须分开报告。

`test_cover_edit_performance.py` 以有空洞FLV证明原片错帧、连续代理正确且不准备无关离线视频；另检查延迟快照仍保存全部证据与最新正文、波形租约在后台释放。`test_style_edit_growth.py` 连续批量修改并撤销/重做，要求样式数量不随编辑次数增长。相关10文件68项通过；额外style_controller和cue_boundary中4条旧夹具/默认值断言在修改前精确模块同样失败，未宣称全仓库通过。首次ASS进程测试受沙箱权限限制，隔离提升后15项通过。

前后窗口、失败日志和原始测量在 `tmp/cover-edit-performance-20261009`；完整范围、构建身份和交付状态见[本轮计划](exec-plans/completed/2026-10-09-cover-edit-performance.md)。首次代理生成、未缓存大文件和其他机器性能没有用本轮暖缓存结果代签。

## 2026-10-08 七项真实编辑反馈

`scripts/verify_studio_seven_issues_headed.py` 在新tmp副本/隔离配置、真实mpv与QTest事件下验证194条恢复来源、Ctrl+A组吸附、Ctrl双边、gap点击/Delete/右键/undo/redo、三态原生恢复，以及0/1/17/23/500/2000ms连续/尺标/回跳。源码、冻结候选、原根入口各53项通过且自然exit0；根入口须经 `verify_desktop_entry_bridge.py` 等待EARLY_INSTANCE_OWNER真实GUI，不以launcher先退出当验收。根27800/GUI173124与实际image SHA已留证。`releases/local-studio-seven-20261008/evidence/`保存结果与操作JSONL。

最终7文件独立offscreen进程91项通过，来源上下文补修23项；P0/owned-audio48项、FLV12项通过。更广23文件的3个multisource失败已在入口基线精确模块复跑同样失败，不冒称全仓库green。生产接缝6秒导出与194条SRT/JSON一致，四PCM窗0ms/>0.9996。原件79项SHA保持、旧程序17415文件逐SHA保持；BuildTruth1121raw/597compiled errors0。

限制：旧23ms状态由日志和原素材坐标显式重建；1ms尺标点击有像素量化；窗口验收使用原生系统消息，未做真实任务栏点击、其他DPI/多屏；三次授权DeepSeek HTTP200仍没有有效新切分，第三次保留响应的本地生产应用回放为partial/原文不变，不能称语义质量通过。人工听审未完成。详细边界及失败原始记录见active计划和交付README。

## 2026-10-08 剪后FLV同步验证

`tests/test_timeline_flv_content_clock.py` 使用真实非周期音频、两个不同PTS空洞FLV及独立从头解码参考，覆盖剪头/换序/重复/留空/健康FLV/MP4/取消/坏代理；12项通过。连同任务音频、音频图、结果投递、字词、Q/W与撤销、60/59.94fps实码导出等共13组132项，见 `releases/local-edited-flv-sync-20261008/evidence/tests`。

`scripts/verify_timeline_sync_headed.py --project <工程副本> --output <全新仓库tmp目录> --seek-cache <隔离代理目录> [--exe <实际EXE>]` 使用正常GUI私有桌面/独立profile，17处QTest时间码跳转、三剪点实际播放/音频消费遥测、真实字幕像素、保存回读及SRT/分轨/JSON解析。必须passed/gui_shutdown/exit0，不依赖assert。原根launcher还须使用交付evidence中的bridge等待实际EARLY_INSTANCE_OWNER的GUI退出。源码旧159cue59门、新API59门、冻结MOSS57门、原根API59门通过。

实际两生产队列MOSS/FireRed/localQwen与Qwen31_filetrans/FireRed/localQwen已运行，均因DeepSeek校对total_timeout标为degraded_success。不能将回退计为远程校对成功。22窗口相关定位不是人工发音起点标注；运动参考帧50–83ms、静止歧义133ms与音频+21/+26ms分账。此工程effect=none，没有动画逐字高亮像素签收。配置隔离须在**任何应用模块导入前**建立；本轮首脚本顺序错误误写两配置，已按SHA门控恢复并记录。原始素材/工程/报告/最终配置SHA与取证一致。

## 2026-10-08 用户反馈编辑/存储验证

`scripts/verify_user_feedback_headed.py --output <全新仓库tmp目录> [--exe <实际EXE>] [--scale natural|1.25]`在私有Windows桌面运行正常quick_start/冻结入口；仅自建10秒测试片、工程、profile、配置，离线守卫，不切换用户桌面。实际WindowState/DesktopIntake恢复、Ctrl与Alt鼠标事件、添加/文字确认/保存回读、设置Save、QMenu删除及QMessageBox Yes均记录结果与PNG。要求每门pass、gui_shutdown和exit0；截图另人工查看。冻结optimize=1，验收不可依赖assert。

源码r4自然175%23门通过；r5受控Qt1.25加入播放头严格门24通过。6个定向测试文件47项通过，test_studio_timing两项旧失败用入口baseline逐字模块复跑同样出现，证据位于tmp/user-feedback-20261008。受控Qt倍率不冒充物理DPI/多屏；模型保存与进程缓存重启、历史根发现由测试核验，没有下载整套权重或搬迁用户模型。冻结自然175%24门与原根launcher受控Qt1.25实际GUI24门/exit0通过；提升后BuildTruth无差异。根入口需桥接器等待实际EARLY_INSTANCE_OWNER PID，不能用launcher先退出0签GUI结果；本轮桥接器/driver及结果保留于releases/local-user-feedback-20261008/evidence。最终入口以PROJECT_STATE最新条目为准。

## 2026-10-07 视觉体系精修验证

源码真实窗口：`scripts/visual_tour.py`（开发工具）在私有 Windows 桌面运行正常 `MainWindow`，隔离 profile 在输出目录内（只复制非密钥设置，不复制 `secrets.dat`），离线守卫，回放保留的真实 GE 任务事件/报告/工程副本，原生 PrintWindow 截图；`--scale` 用 Qt 受控缩放（`QT_ENABLE_HIGHDPI_SCALING=0`），`--lang/--theme/--size` 可重复。首页场景另记录最小宽度驱动与三卡密度/换行（`geometry[].widest/cards`）。退出码 0xC0000005 为 `os._exit` 时 mpv/Qt 卸载，以 `result.json finished` 为准。

冻结程序：`tmp/visual-refresh-20261007/frozen_check.py`（临时 helper）用私有桌面 + `TWOBYTEASR_TEST_ROOT` 隔离 profile，只用既有启动环境（RAISE/SIZE/THEME/OPEN_STUDIO/PROJECT）启动根启动器或指定 EXE，捕获后 WM_CLOSE 并记录自然退出码。捕获进程必须 `SetProcessDpiAwarenessContext(-4)`，否则 175% 下窗口矩形被虚拟化、截图裁切。本机实际显示为 3840×2160 / 175%（AppliedDPI 168），Qt 受控 1.25/1.5 不能代替自然 1.75。

回归：UI 定向 30 文件逐个独立进程（`tmp/visual-refresh-20261007/run_ui_tests.sh`），失败项逐条与入口基线代码（`baseline-tree`）复跑一致才判既有；`test_run_reentry_guard` 夹具缺 `speaker_source` 在入口代码同样失败，末尾 smoke 用例会挂起至超时。

## 2026-10-07 本机日常工坊定向验收

最新源66a4d9…84db/1391、实际dist EXEa8c594…64a43/Buildb77d1dd+，根launcher及两shortcut原SHA。固定17153项逐SHA无变化；同固定source脚本BuildTruth1374raw/590compiled/7inputs/8assets errors0。正常原根启动C#早退出0不代表GUI成功，外层回执同时跟踪实际QtGUI PID、正常退出与aboutToQuit。main37008→35444/job e816790e，72门/exit0；restart94540→92628，50门/exit0/无模型worker。真实无hook用户配置另2112正常主窗关闭0，原组合/settings/Qt主题键保留；runtime_paths只同步3类新程序定位字段，不假称字节全未改。

新guarded workshop-daily仅接受cwd或launcher invoker cwd/tmp下owned project/profile；QSettings转INI到owned路径，不用TEST_ROOT过滤正式稳定外部env/model。正常Home点击实际choose/start，12.01s真实1.5B worker44604/冻结bundle workers/稳定3.12.13/固定权重；单流5块/尾空块完整，MOSS无观察调用，实际Fire37228/Qwen43852。3cue工程→真实Studio→显式SRT按钮、真实成功框、两文件回读字和时间匹配。degraded不是声学PASS。Studio准备层过渡帧不当作编辑页像素证据。首次Information框在初始dialog.exec退栈后才创建，审计器仅对已写产物的指定成功框允许确认，Warning仍FAIL。

源码及冻结实际截图查看三宽度共享ModelCard、两版紧凑弹窗、技术字段；取消不写任何runtime/UI配置，下载不换主稿，独立7B卸载存储管理入口定向测试，无真实删除/重下。新UI17/资料17/optional19/原工坊17/独立存储入口1分别通过；既有technical40过4失败保留，不以before-source也FAIL免除影响、不签全仓库。7B正式一次预加载资源BLOCKED/load0/infer未执行；Mac/真值/公开许可未验。失败原件与外部driver辅助窗误定位保留，后者精确owned PID/实际主窗WM_CLOSE自然退出，不强杀。

交付52小证据文件约6.4MB，不含private profile/凭据/weights/原视频；原绝对指针不改，main PNG重启前迁入main-images，并由INDEX与图片SHA精确映射，不能把重启图覆盖计作原main图。固定输入后来移动source-fixed保持指纹；最新[交付](../releases/local-model-workshop-daily-20261007/README.zh-CN.md)。

## 2026-10-07 R3 最终执行证据

最终固定R3源17e367…f680/1389、EXE917a39…16bbe。独立正式PROFILE四角色底层Python/标准库均在本轮边界。新QA recognition-unified-final-r3-v3九组当前job/LIVE/封存/自然退出核验完成：219 PASS、0 FAIL、8人工质量NOT_EXECUTED；另存9组1323cue匿名听审，空human栏。MOSS冷1/1/1、cache0/0/0；Vibe真77块连续会话、尾flush/MOSS0，cachedC仅主模型0，FireRed/Qwen辅助调用按实际记录。

外置源码副本可恢复隔离期间正常冻结Studio181、工坊43、完成页11门均PASS、自然exit0/provider0；完整18628项前后SHA相同恢复。原prepare18548项与运行副本80pyc/.git/index差异不掩盖。正常窗口128帧/60fps/末帧解码、三档木刻透明缩放、中文手改、保存重开、分轨字幕、真实编码取消已执行且原图已看；音轨none，CPU音频trim证明单列。3个模型worker取消为同固定源production bridge实测，不当作模型UI取消。7B仅1次实际预加载guard/load0/gen0，下载完成/资源BLOCKED/推理未验证。

定向自动回归按文件offscreen隔离：host11、frame18、原生11、高级5、静态3、MOSS17、optional19、selection9/cache2分别PASS，重叠不累加为全仓库结果。首次未隔离测试沙箱拒绝/首次LIVE别名采集失败/SystemRoot包装器NO_GUI_LAUNCHED/旧R2 host未执行与127尾帧FAIL均保留原件，新实测独立签收。声学真值、Mac、完整AI迁移及许可清关不随工程测试通过。证据复制目录与各原SHA见R3/evidence/acceptance-final-r3-v3。

## 2026-10-07 统一候选验证边界

首轮live进程审计发现optional venv仍基于系统Python312，不能计独立通过；已另存失败并修订正式pinned managed Python与逐进程环境清理。真实PS7/WindowsPS5 tiny native-child验证分别覆盖不存在/有值/空值/失败恢复，主工作区11门通过；真正pip sync/本地pyannote构建与最终worker仍以本轮实际回执为准。managed Python可重新导出PYTHONHOME，外层启动时清一次不足。MOSS/Qwen启动器Popen PID与内部worker os.getpid不同，本轮冻结QwenCIM已保存父子链；验收v1误判保留，另存v2核sealed当前RPC归属，不能回填相同PID或冒用旧PID。

本轮独立validation根通过正式managed/optional bootstrap创建main/MOSS/Diari/Vibe运行时，按固定SHA定位既有权重；不使用下面旧MOSS验收的`.pth`复用方法作为本輪独立环境证明。所有配置/注册表/缓存/模型路径在自有测试profile，模型没有默认打包。normal headed走独立Windows desktop且不切换用户桌面；沙箱实例锁/IPC拒绝与真实应用失败分别记录，只停止本轮创建的准确PID。

真实对照走`quick_start.py/新EXE --optional-models-audit spec.json`正常queue，统一223.296s媒体、同basename/context、all_dialogue、local Qwen/FireRed，关闭云校对/AI断句。每run保存input/PCM/raw/报告/工程/cache快照及实际role解释器；host_priority另组，缓存当轮0worker/PID空。没有人工真值时只签工程合同，不签声学准确率；7B只校验文件及资源，不加载重试，Mac未执行。

`scripts/verify_unified_studio.py`从正常Home→Studio库→实际工程导入，在自有副本上透明MOV导入/缩放/保存重开/实际视频输出及活编码取消；completion模式明确是旧报告UI回放，不冒充新推理。BuildTruth从同一固定stage脚本比较新EXE的raw/compiled/inputs/assets，实际冻结UI身份与真推理另验。构建后固定输入不继续改，附件元数据在交付副本生成；每个失败保留原回执，新修订用全新输出目录。

## 2026-10-06 MOSS full_context 验证

本机本轮实际已有 `.venv-main`（Python3.10.11/Torch2.11.0+cu128/Transformers4.57.6）和 `.venv-moss`（Python3.12/Torch2.11.0+cu128/Transformers5.14.1），无需重建或升级。下方早期“无现成环境”陈述不作为本机当前事实。官方 processor 30s 特征块是同一生成的内部输入，不能按其数量判断应用转写次数。

工程回归按文件使用 `scripts/run_isolated_tests.py` / `QT_QPA_PLATFORM=offscreen`；本轮最终固定源码14个文件/selector、114项通过，证据 `tmp/moss-full-context-20261006/fixed-regressions-r2/result.json` 记录前后同一源指纹。新 `test_moss_full_context.py` 17项将完整波形运输、原生标签/重叠、180秒旧边界、缓存隔离、取消/任务归属、token/上下文和同输入OOM有限重试分开验证。故障注入不等于实际设备OOM或声学识别质量验收。宽范围旧测试失败与误指定不存在文件的运行记录保留，不声称全仓green。

真实本地推理用 `scripts/verify_moss_full_context.py --audio <素材> --output <全新tmp目录> --pipeline [--exe <准确EXE>]`；关闭云端校对/AI断句，任务报告、缓存、音频副本、运行环境启动器均隔离在tmp。权重仅只读硬链接复用，小配置复制，既有依赖通过.pth复用，不安装或升级。检查真实worker路径/PID、完整样本指纹、一次generate/结束EOS、原输出/解析/最后时间及各阶段speaker分布；缓存命中必须分别显示本轮0worker/0generate和source_execution。

正常窗口验收用 `scripts/verify_moss_progress_ui.py --project <本轮工程> --worker-log <真实日志> --output <全新tmp目录> [--exe <准确EXE>]`，走隔离Windows桌面的正常入口。真实阶段日志回放只证明状态显示；完整工程保存重开、名字颜色、重叠cue及实际组合/分轨SRT和JSON另逐项核验。源码/冻结须分别验收，不以offscreen或中间包替代最终EXE。剪后任务音频的真实FFmpeg渲染已由 `test_timeline_recognition_input.py` 覆盖；新MOSS运输测试核对传入全部PCM，不能退回原片。

223.296秒真实源码1/1/1、短片18秒及旧报告对照均保留。没有逐字/逐speaker人工标注，VAD和段数、标签数、尾部时间不能证明身份或同时讲话全识别。最终候选身份、BuildTruth、冻结运行和限制见[交付](../releases/local-moss-full-context-20261006/README.zh-CN.md)及[本轮计划](exec-plans/completed/2026-10-06-moss-full-context.md)。

## 2026-10-05 完成页宽幅与目标视频码率

先显式设置 `TWOBYTEASR_STARTUP_TRACE` 到任务tmp，再进行任何产品import；`TWOBYTEASR_TEST_ROOT`不独立重定向早期trace。GUI/编码/构建由root串行，private Windows desktop只运行核实自有进程，不抢用户桌面。QA root下启动不刷新共享setup完成标记，普通开发安装自愈行为保持。

`verify_completion_real.py` 经正常quick_start/准确EXE进入实际终态 `_handle_result`，保留真实报告，明确不是新ASR。受控DPR1/1.25/1.5与 `--scale natural`（清除四项Qt倍率覆盖、实际Windows1.75）各自记录，不把controlled倍率称为已修改物理系统100/125/150。18次几何与36整窗截图包含三语、normal/max/narrow、fold展开收起/长文/正常业务。父层去12px top后viewport高度变，前后比较应只要求同逻辑window/DPR/PNG，历史详情独立dialog不混为完成页整窗。字体不缩小，英文按三列共同最大内容sizeHint增高，窄窗滚动。

`verify_export_target_real.py --project <只读工程副本> --source <真实源或保全副本> --scope controls|short|full|queue|edges --variant authored|native|alpha --audio aac|copy|none --encoder-plan mixed|software|auto --output <全新tmp目录> [--exe <准确候选>]` 从Home实际进入Studio并用真实Import/Render控件。只有文件选择返回值adapter，combobox以F4/Home/Down/Return实际键盘激活；不得setCurrentIndex伪装控件输入。较新autosave须校验原graph封印后只重绑tmp副本路径，原工程/源/旧成片逐SHA核验；工程159.400与容器159.408分开。

实际worker的每个Popen记录argv/PID/purpose/stderr/退出；Node冷生成透明层记录内层FFmpeg。实际 `-/filter_complex` 或 `-filter_complex_script` 所引用文件按真实cwd读取，临时目录销毁前存脱敏原文及raw/saved SHA，不能用另拼的理想graph代替。cache hit时trace里理想Remotion命令不代表本轮启动，须用actual processes/children日志。ProRes4444字幕中间层不是完全无损；源视频是否经过低码率中间片须单独查actual路径。

成片ffprobe/完整解码在worker，packet流式按minPTS/max(PTS+duration)计算有效呈现时长，B帧/AAC priming与未知范围明确处理；video/audio/container不混用。不可靠测量不给目标回填。目标±10%是本次159.4秒代表工程的验收要求，不是所有内容的编码标准保证。正常UI进入的单遍完整工程已达到范围，未触发两遍条件。

software/auto各三个目标用正常控件和真实输出；queue提交后改实时项目/UI/范围，核frozen job/revision/actualargv。edges同名核SHA前后，取消等待actual主编码仍活跃，不把准备阶段取消冒称编码中取消。Native与static AV图请求copy都实际AAC192k，不能把audio存在门或请求copy记为流复制；7处before分支SHA证明既有行为，真实stream-copy仍未签收。混音必须actual graph加decoded PCM/RMS验证，audio存在门不足够。新15 fallback和48参数为模拟/静态能力，不当GPU实测；整test_studio_render11与另static3含真实低分辨率fixture/probe，分类明示。原定向145加audit3/log4为152，重复跑不累加；完成页43/QA marker2及原115/37/50/8交叉范围分列。

最终候选以BuildTruth、所有实际CreateProcess command/PID、packaged/executable/source/channel、EXE SHA、GUI shutdown/自然exit0/provider实际0核验。completion driver缺normal_entry_command时读取真实desktop.json，而不是补写猜测。后验全源码及打包输入SHA再核；独立画面对照保留同帧完整PNG，场景ROI指标只排除不同烧入字幕，不能用全帧新增文字差异作为压缩损失。真实GPU/分段并行、物理系统缩放及真人IME未验，不写通过。见[当前交付证据](../releases/local-completion-bitrate-20261005/README.zh-CN.md)。

最后实际候选16驱动组、独立quality-r2、mixed PCM、16新材料保护/49旧对象分类和运行后BuildTruth已通过；Python3.10.11/Qt6.9.2/PyInstaller6.22.2，主FFmpeg9.0与Remotion内层n7.1分别记录实际路径/版本/SHA。已保留非致命Node关闭警告与QA相对路径初次失败；全矩阵通过仅指列出的门，不扩大到物理DPI/IME、GPU、stream-copy。

## 2026-10-04 最终r5真实入口、JSON与全片交付

外部入口driver必须在导入业务前install TWOBYTEASR_TEST_ROOT，private Windows desktop及TMP profile/QSettings/用户路径隔离。正常source/EXE验证cold/running/starting排队、显式文件优先、home/library延迟、dirty Save/Discard/Cancel/损坏/版本/缺素材保留；entity专门控件门验证范围/过期/undo/save。r5 candidate cold/saved55950各44门及真实20个进程0；saved55950冷首图必须直接看末句像素，不能凭44 passed推断无旧字幕。source104门/87回归与自然尾段暂停恢复另有证据。

现UserChoice审计用TMP association-experiment/verify_external_project_entry_r2.py --bridge association，AssocQueryStringW只读→ShellExecuteExW实际当前关联，不注册测试类；强核root与daily GUI1ed7/275ee，UserChoice/command/当前设置/正式16ae工程前后SHA及真正GUI0。根earlyexit不够。最终root44门通过，但不是Explorer鼠标双击；dirty-save黑客户区图不计对话框视觉，部分timecode叠绘未闭环。

JSON通过正常EndpointEditor连接及Studio当前词库AI校对，保留input/request/final/events/preview/取消/原件SHA。AG/Grok按实际版本native schema，HTTP现有生产校验，不降能力或换供应商取绿。原35完整r1 live Grok70.641s/35成功0回退/3可接受Preview/取消，31诊断41.390s完整成功；r5七AI文件+非ASR llm_config函数字节/AST等价，不称r5另发请求。终态success后CLI cleanup1与GUI0分列；早期超时等原始失败不覆盖。

Filetrans新生产全音轨必须只读配置/加密凭据，真实PCM0–56.2133125、canonical3/weight2/context40/零alias、task_id/parameters/原生结果、OSS清理落TMP，凭据/私有URL不收入公开文本。局部FireRed/Qwen3及普通词复核范围和分歧另列，不冒充完整新ASR或human真值。最终cloud60回归、中英日38/42/42正常控件，实际Win32占用partial/retry和owned删除/未知保留，模型工坊337套件0下载/推理。

最终r5完整export走正常GUI按钮，21.137s到可用，独立-xerror全解码3610帧/60.166667s，逐张直接view本次七PNG确认原三个重叠pair/尾句/音尾后字幕清空。56.5–60.1解码PCM峰值0不等于人工听感。画面55.0667/音轨56.2133/容器60.160 AAC预滚三者分开，原字时间和rate不stretch；ASS30fps/AVTB边界保留。

Setup实际AUDIT安装54.047s/升级63.906s/卸载2.953s及正常GUI0，17286shipping与真实daily逐SHA；后生webpack缓存不混入sealed payload。配置/用户sentinel与AUDIT键清理、真实registry前后SHA核验。AUDIT明确跳全局关联写和归属卸载，不能替代真实全局安装/Explorer/cleanVM。独立源ZIPCRC/16561文件/1008输入→normalGUI44/0→postGUI全SHA复核，不称完整第三方原生重建。

最终来源和27成员SHA/6SRT/36 CSV+JSON只读一致性、49文本秘密/签名/私有URL检查；历史custom.base_url官方性未知保留manualreview，不用单个passed掩盖。保护33历史文件仅32匹配，realsettings使用期间变更无法精确归因/恢复，337TMP隔离和时间证据保留；最终root current值前后相同，不回滚用户配置或把旧baseline标绿。五历史源路径缺失但15保全副本正确，源路径和副本不能混称。

Qt相关组独立offscreen，root94/CLI80/tail87/export24/cloud60有重叠，不求和或宣称全库绿。未改字体溢出、旧factoryspy失败保留；真实headed/plain launch在sandbox早期guard失败先查owned范围，仅对owned私有错误框正常WM_CLOSE并等待exit2，fresh批准launch另记，不强杀、不重跑用户活动实例。证据汇总[最终README](../releases/local-real-use-20261004/README.zh-CN.md)与本轮active plan。

## 2026-10-04 实际 32 cue 重叠、保存与分轨导出

`scripts/verify_overlap_review_real.py --plan <tmp/review-plan.json> --output <全新tmp目录> [--exe <候选或日常dist绝对路径>]` 使用正常 source/EXE、隐藏私有 Windows desktop 和隔离用户数据。输入是已保全原 31 段 ASR 的实际工程副本与媒体 SHA，不构造 cue、不调用模型/ASR、不宣称缺失台词恢复。QTest 精确输入 10000/12000/12450/13700ms；实际时间、active IDs、重叠 rendered IDs、mpv 合成字幕 PNG 与 HWND PrintWindow 均保留。保存后重开要重新进入暂停，再精确 seek；可选 mpv 属性不可用仅记诊断，不放宽媒体时刻或字幕门。

源码 r3 为 93 项通过、32 cue/原 31 ASR/6 USER_EDIT 文本保持、5 份生产 SRT 解析与逐文本投影通过、provider 0/外网 0、GUI 正常退出。候选包和日常 dist 使用同一个已审计划分别运行；各自必须 `passed`、`gui_shutdown` 和实际 GUI exit 0。

根 `2ByteASR.exe` 会先退出。任务 tmp 的 `root-verifier-prep-r1/verify_daily_root.py` 包装现有 driver，保持私有 desktop 至真实 daily GUI 结束，并用实际 Windows 句柄核对 GUI 路径、PID 与退出码；`root-entry-result.json` 单列根与 GUI exit、Build Identity、EXE/receipt SHA。只看根启动器 exit 0 不能认定 GUI 通过。本轮 source r1 的可选诊断失败与 r2 重开后继续播放导致 seek 超时证据保持，不能替换成 r3 成功回执。

本轮最终冻结候选studio-candidate-r1及根日常studio-root-final-r1均93门/完整退出通过，实际mpv双字幕图已直接读图。agy读图调用因未登录失败，保留输出并使用技能允许的直接图像兜底，没有宣称agy成功。BuildTruth与完整载荷SHA守恒通过；这些检查只证明现有32cue和人名校正副本显示/输出正确，缺失第二声部文字仍开放。


## 2026-10-04 完成页与真实规范词链

本轮固定四份用户 SRT、32-cue 工程及31原始ASR处理记录于 `tmp/completion-valorant-20261003/original`。`scripts/verify_valorant_real_ai_chain.py` 仅现有角色配置、最多2 HTTP；规范词测试必须剥离别名，不能预埋错词答案。另将明确映射离线和实际响应离线重放分列。

`verify_completion_real.py` 从正常 `quick_start.py` 或 `--exe` 启动，读取保全终态经 `_handle_result(QueueResult)` 进入生产完成页；明确是旧真实终态回放，非新 ASR。成功/失败/取消/批次结构覆盖另记，不冒称新真实识别。原生 PrintWindow、正常/窄窗、DPR 1.75/2.625、三卡真实操作、菜单及默认折叠均有证据。

`verify_glossary_manual_case.py` 用旧真实词库副本在正常 UI 新增/编辑/保存，并第二进程重开验证大小写/修订/学习保护。`verify_glossary_review_real.py` 使用有 SHA 来源的实际生产结果计划，检验后台线程、取消、过期人工修改、diff、一次撤销及保存重开/分轨输出；`--live` 仅源模式，现有配置/只读凭据/最多2 HTTP。本次2真实请求已获批并保留完整 SSE，后续冻结验证复用其回放计划不增加请求。

相关回归分文件/offscreen。既有 grouped 子缓存测试仍失败；旧 FakeButton 国际化绑定和整个日志测试进程退出问题未归因为本轮，保留失败输出，不用定向测试冒称全套通过。没有声学人工判断，折/So仍待审核；服务无原生搜索，联网核验未完成。

## 2026-10-03 术语与 CLI 本地修复验收

`scripts/verify_terminology_effective.py --output tmp/<全新目录> --cli-receipt <脱敏实际回执.json> [--exe <候选或日常 dist EXE绝对路径>]` 使用正常 quick_start/EXE、既有私有 Windows desktop、隔离 APPDATA/QSettings/词库/工程。实际生成 6 秒媒体和三条字幕，不注入识别成功，不调用 ASR/云端；Grok GUI 部分明确重放另一次实际最小请求的 426 回执。验收涵盖新库即时 Home 可选、多库/改名、规范大小写/0、编辑/导入保护/导出、试用和表格真实像素、Studio 逐项应用/undo/redo/保存关闭重开/预览/四格式合并分轨导出、过期扫描拒绝，以及完整退出后第二进程恢复 5 项。每次必须同时 passed、gui_shutdown、exit0；optimize=1 下使用 require/check 门而非 assert。根启动器另以控制器保留实际自有子进程句柄并取得退出码，不能只等待启动器退出就判定GUI失败或通过；启动器/GUI两进程实际exit0回执单列。

`verify_studio_build_truth.py <EXE> --output <JSON>` 以原 Git 根枚举源码、比对真实 raw/compiled/构建输入，不能用无 Git 镜像的 0 文件指纹替代。当前 source/候选/daily evidence 汇总在此次 outputs/2ByteASR-修复交付/验收；178 相关回归通过，`test_terminology_polish_budget::test_grouping_final_request_packing_reuses_successful_children` 在未改原源码和修复后均失败，属于既有分批缓存问题。没有新的整段 ASR 推理、CLI 真实升级或升级后成功证据，不把 GUI 重放视作实际连接通过。

2026-10-03安装包上传验收：准备阶段对两已验收安装包及改名上传副本重算完整SHA/大小；上传后检查GitHub asset607662418/607668245为uploaded，服务端digest与原文件981d62c8…cdf1ea/2c3d8a19…3aeaf完整相同。独立207bytes校验表asset607671507实际下载逐字节一致。原5附件所有选定元数据、另一Release正文/标志及repo private保持；正文回读准确，最终8附件。main README API回读逐字节一致、blob2345896a/commit e17d415d、准确父f8053faf且唯一文件README；相关Actions运行0。本地README仅施加五个本任务hunk，保留先前图标与架构链接差异。没有重新执行包内功能测试，相关运行证据承接上一轮安装包验收；本轮只声明分发/文字验收。证据复制22文件逐SHA通过，总passed=true，见[远端上传回执](../releases/0.5.0-blank-project-setup-20261003/github-release-evidence/verification.json)。

2026-10-03双平台Setup验收：Windows从准确载荷生成Setup981d62c8…cdf1ea，真实AUDIT隔离安装/17,067逐SHA/安装EXE36项空工程GUI/BuildTruth零差异/正常退出/实际卸载全部通过，日常17,118文件保持。同机隔离安装不是清洁VM。Mac实际标准macos-15 arm64单场37109978524/10e2615652fe6395972329df6699364608cb66b0严格success（17m27s）；154项原生定向测试152通过/2明确平台skip。DMG安装副本36项空工程通过，同built.app的ZIP搬移副本真实CPU/Studio35项/重启新媒体/四字幕格式/12秒640×360 H.264+AAC360帧全解码及中文、真帧/硬件均通过，实际PNG已读图；不是把两入口混为同一个执行路径。DMG完整18,739条内容/模式/链接/签名回读、只读mount正常detach；两官方ZIP/137成员CRC/SHA、135选入文件541,260,253bytes和最终520,628,566bytes DMG SHA2c3d8a19…3aeaf均核验，总verification passed=true。首次sandbox/短暂API只读失败、单流partial与验证后的Range续传保留，CI仅attempt1。本机75定向回归与原生回归有重叠不相加；Mac15+/arm64、ad hoc未DeveloperID/公证，整模型MPS/IME/听感/长任务/完整布局未验。证据见[本地交付](../releases/0.5.0-blank-project-setup-20261003/README.zh-CN.md)、[完成计划](exec-plans/completed/2026-10-03-blank-project-windows-macos-setup.md)。

## 2026-10-03 新建空工程与日常冻结入口

`tests/test_blank_project_projection.py`验证合法零时长工程构造/validate/save-load、timeline/source投影、零时长组保留及真实变速剃刀合并；与razor_caption_conservation/studio_clip_edit/studio_project_controller按文件独立offscreen、隔离配置执行共49项通过。

`scripts/verify_blank_project_headed.py --output tmp/<新目录> [--exe <候选或根启动器>]`沿正常Home→Studio工程库→实际新建/保存/返回按钮，在私有Windows桌面验证四次完整readiness、空时间轴、身份和保存重开。APPDATA/LOCALAPPDATA/QSettings/工程隔离，禁止外网与供应商，原生PrintWindow截图留存；正常window.close及aboutToQuit确认，不直接quit。源码/最终冻结/根入口各36项通过，是重复覆盖；根子进程exit0且身份准确。

冻结Build Truth981输入/964原文件/502编译模块/7构建输入/8资源零差异；17,067文件提升前后全SHA一致。首个沙箱Qt启动停滞和非标准metadata文件名造成的首轮身份/Build Truth失败保留，不作为通过证据；标准basename修正后重新冻结验收通过。回执在tmp/blank-project-20261003，关键交付证据保存在releases/0.5.0-blank-project-fix-20261003/evidence。无新模型推理或全库回归声明。

## 2026-10-02 worker身份与真实Mac主流程（两次新CI已结束）

当前准确原生源码/workflow为ce3f9ff58da7f9c6353e7ebd61ff3e6d6fe46952，run36960889684/attempt1。6个早期真实POSIX venv测试通过；主套件74条中72通过、2平台跳过。共享Windows回归130通过1跳过，准确冻结私有Mac输入128通过1跳过2明确Windows开发夹具排除，测试环境offscreen、移除凭据、云端调用0。两次新CI均严格failure；首场工坊通过但Home selector/audit及worker资源根失败，定点修正后第二场真实Home推理和工程保存通过，Studio readiness仍未通过。

新.app实际arm64架构/外链/ad hoc签名、Unicode解压搬移、最小PATH二进制与LaunchServices正常入口均通过。GUI冷工坊固定单一SenseVoice CPU模型就绪后，独立Home启动同一外部venv入口，before/after import、argv/cwd、find_spec/分发版本及安装/登记对照已保留。旧resolve反事实失去venv身份得到funasr_spec=null；旧失败缺身份，不宣称历史独占原因。首次Home非缓存真实识别得到4条中文cue；Studio进入等待90秒失败，编辑/字幕按钮/成片未执行。第二次正常打开同profile，登记/runtime/model文件完全不变、无override/下载；同媒体短任务ASR缓存命中，不能称第二次新模型推理。独立Qt真帧/中文栅格机制、VideoToolbox短探针通过，整模型MPS/物理IME/人工听感/长任务未验。

原始五份应用和首场新应用保留；两个新运行对象、完整私有输入与回执见releases/0.5.0-macos-native-20261002-r4/HANDOFF.md。只上传必要回执与app、留1天，长期本地归档；无模型/venv/cache上传。每次新额度复核，结束新观察744/2000min、应付0、预算0StopYes；存储取整显示0/0.5GB(7%)有延迟，不承诺即时容量。无第三次自动CI，尚未完成Studio主流程。

下方旧五次范围为历史，不能作为当前状态或新授权。

## 2026-10-02 Mac追加原生验收（实际五次已结束）

五次追加原生CI均已实际结束、attempt1。最新run36893768101/source与workflow同61ccea07e22ba8434030a2561779da801b4ad7c4：固定官方媒体取得/安装身份、真实arm64.app、外部动态库/ad hoc签名、Unicode解压搬移以及搬移后二进制与LaunchServices两路最小PATH正常启动均通过。真实ZIP472740506bytes/SHA860d351369eec2583d7b89387d50a4304310176fe5dd7c4185d736f1f7914cd6先归档保留；独立Qt QVideoSink真帧/字幕/焦点/快捷键/倍速/EOF、VideoToolbox25帧无软件fallback与原生61回归/2平台跳过通过。GUI冷准备已安装CPU依赖并校验单一SenseVoice五文件，正式加载worker却报No module named funasr，模型准备失败；中文Home识别/Studio编辑剪切保存重开/实际字幕按钮及短视频未执行，整个job严格failure。MPS可用与tensor通过不说明整模型MPS已验。

五份应用与诊断按GitHub artifact digest、ZIP CRC、选定成员SHA/大小保全。最新startup要求两路正常入口、可见MainWindow/资源回执和进程正常退出；槽3/4可见窗口但75秒超时仍为failed，不倒写成功。真实SpringDialog动画finished回归先复现失败后定点修订，槽5完整通过。模型加载失败与未执行Home/Studio分列，不以pip成功或文件100%代替ready。worker解释器完整路径未保留；runtime_registry候选resolve可能追随venv符号链接为基础Python，是代码推断，下一次须记录actual argv/sys.executable/sys.prefix/site-packages并验证，不当已确证根因。零云端AI调用。两个追加加后三个槽全部使用；最终账单310/2000min、Actions应付0、预算0StopYes，存储取整不表示即时零占用。

## 2026-10-01 Mac媒体固定取得第二次原生尝试（封存历史）

真实run36882470527/attempt1，workflow/source同d41b3359，媒体准备在原core目录带runner预置改动时失败，后续均未执行。完整诊断四载荷9135bytes与原始Actions ZIP11056bytes已验证SHA。之后e132fda9仅经本机24定向及完整私有快照55通过1跳过，尚无新原生验证；测试均清除继承AI凭据、零外部请求。初次本机扩展两个会话测试受继承凭据干扰，失败回执已脱敏，不能作为产品失败或安全通过证据。原生路径、receipt、归档与执行SHA分别绑定；`isolated_core_checkout`文件级成功/失败恢复测试保留runner原变更与无关keg，builder禁止另查PATH/API。`macos_ci_status`把捕获启动失败与app存在分列，末步enforce不能因builder exit0冒称启动/GUI通过。当前单次授权已用完。详见Mac分层状态与新HANDOFF，首次38native/MPS tensor证据保留但不移植。

## 2026-10-01 Mac 桌面与 Docker 退场

本轮普通用户和开发者说明分别在 `docs/deployment/macos-experimental.zh-CN.md` / `macos-build.zh-CN.md`，A—F真实层级在 `macos-validation.zh-CN.md`。Mac使用Qt QVideoSink真帧内嵌、独立PCM音频所有者；`--macos-media-smoke`为headed真实解码/定位/暂停/倍速/字幕/快捷键检查，不是旧外部mpv窗口或静态帧。Windows当前`.venv-main` Python3.10.11/PySide6.9.2运行56预览回归与28headed检查，通过只说明该主机覆盖。GUI原生自举需要Mac实测；31项平台/GUI/进程回归、38共享工坊/API/密钥测试通过，环境扩展60通过7失败保留：3ensurepip夹具、3旧MAIN夹具缺psutil7.2.2、1无interpreter的mock预期顺序；封存repair baseline复现两类，不放宽旧断言。Root另外21平台/交付合同、9GUI、39既有AI/剪切通过，分组有重叠不能总加。Docker历史成功回执只归档，不改写为失败。

唯一私有CI36875057224固定源码596bc062，标准macos-15 arm64、60分钟、无付费LLM、无重跑/Release：实际macOS15.7.9 CPU依赖/导入和38回归通过2跳过，FFmpeg9.0.1_1/mpv0.41.0_9与锁9.0.2_0/revision10不同，PyInstaller前失败，没有.app，后续B—E及实际硬件编码skipped。MPS可用与小tensor通过，整模型未验证。原始artifact11168791260 ZIP1196341bytes/SHA566f3849…edd32和6件内部回执逐SHA保存。之后仅本地增加安装前API刷新/媒体版本/revision/bottleSHA门和早期输入回执，9测试通过，未推送/再跑。预算/付费设置没有改变；真人IME、听感、整模型MPS、长任务不由Windows/offscreen/tensor代替。

## 2026-09-30 三语本地化复现

当前 `.venv`（Python3.12/PySide6 6.9.2）和 `.venv-main`（Python3.10/PyInstaller）实际可用；下文“无 dev venv”是历史环境描述。`scripts/verify_ui_localization.py --output tmp/<新目录> --theme grape [--exe <绝对EXE路径>]` 从 quick_start 或真实 EXE 正常入口运行，使用既有私有 Windows desktop 和隔离 APPDATA/QSettings/工程根，不切换用户桌面。90项检查覆盖连续切换、实际卡片文案、旧/新默认名、自定义中文名、列表/右键/删除取消/离线/路径失效、Studio 五工具页/说话人/替换/快捷键、工坊详情/术语/设置、未保存字幕/选择/播放头/撤销栈/识别配置不变；退出后再启动验证日语恢复及原工程打开2项。

真实4秒合成媒体编码导出成功；识别运行/完成/失败和导出失败属于明确标记的受控回调，未运行新模型推理或付费 API。截图是实际 Qt 窗口 `grab()`，非网页模拟/换字图片；原生 mpv 子窗口不包含在该采样中，中心可能为黑色，不用此证明视频预览画质。自适应 splitter 像素记录单列，不纳入字幕工程内容不变比较。测试源 `tests/test_ui_localization.py` 检查词条、完整格式参数、动态重绑定、嵌套消息、用户参数保护、业务ID与命名边界。证据根 `tmp/i18n-20260930`，最终冻结入口以计划中的路径和源码 SHA 为准。

## 2026-09-29 当前工作区的最终Setup验收（r5/r5b）

安装包身份以`releases/0.2.6-test.2/构建与验收报告.md`及SHA256SUMS为准：Setup SHA `9c64952b…43c857b6`，EXE `79aa3ae3…3f10d13`。用真实Setup在仓库外中文空格路径安装，16573文件逐SHA一致；测试EXE从安装目录启动、cwd为安装目录、PATH仅系统目录，配置/模型均用本轮独立目录。控制器可用开发Python，产品实际进程及模型解释器不使用开发venv。宿主普通用户隔离验证**不是干净VM通过**；用户已明确本轮VM未验，不继承旧包结论。

最终14文件110定向测试通过；GUI55字幕/10重开/37多素材/29配置MP3/20重开检查通过；实际2秒60帧字幕成片及3份SRT独立解码回读，升级旧test.1与卸载均成功且6类合成用户数据保留。SenseVoice在全空目录87.125秒准备、短语音识别及重开5秒复用通过。MOSS在另一个全空目录823.562秒准备，官方两名真人20.78秒A-B-A-B短worker与实际GUI识别通过，最终18字幕/2轨/2份SRT。不是自然对话/中文识别准确率评测或最低硬件承诺。

不得汇总成全绿：旧源码卫生2项、旧environment-lock结构断言、MOSS旧综合脚本在11项识别验收后的一项E旧断言保留；当前E专项已通过。独立MOSS控制器首轮误读原注册模型的结果作废，设置隔离模型根及随包ffprobe后重新取得有效结果。阶段失败、中断安装器和重跑控制器的完整记录留在`tmp/release-20260929/evidence`，不能拿中间包测试替代最终包。正常开始菜单/桌面快捷方式、首次向导及只读安装树的完整模型准备未实测；安装后测试生成的字节码/PowerShell缓存不属于干净载荷。公开许可/渠道未关闭，未签名、未上传。

## 2026-09-29 播放头目标、命名历史与删除检查页

`scripts/verify_cue_affix_checks.py --output <新tmp目录> [--exe 2ByteASR.exe] [--restart-from <上一轮目录>]`使用正常入口、私有Windows desktop、隔离QSettings/工程、QWindow键盘与鼠标事件及真实播放器。源/EXE验收A/A/B/B、手选旧A、Esc/空白取消、首条前/反向seek、编辑A跨B分页过滤提交撤销、Q/W，随后实际导出2秒视频及三种合并/分轨字幕；重启复制仅测试QSettings验证空值/MRU。根启动器会先退出，必须等实际子进程result.json，receipt附绝对EXE路径与Build Identity。默认禁供应商/外网，不做真实新模型推理。

新增test_playhead_edit_target、test_removed_checks_and_clock_ui、test_export_affix_history及test_export_preview_range；底层全解码不以file.exists代替，JPEG预览接受limited/full YUV源。相关旧用例的6个失败在入口旧包复现并记KNOWN_ISSUES，不降低断言。所有证据在tmp/cue-affix-inspector-20260929；不得用本轮已废除E语义的旧moss-cue-paging审核结论代替新E验收。

## 2026-09-28 多素材与口播停顿

`scripts/verify_studio_multisource.py --output <新tmp目录> --user-project <只读工程> --detect --long-play [--exe <独立候选>]` 使用正常启动入口、私有 Windows 桌面、隔离工程/设置/模型与运行库登记。检测 fixture 仅复制现有 2.3MB FireRedVAD 权重，测试 venv 以 .pth 读取本机依赖；不写入用户模型/设置，不调用云端。取消和检测均走真实按钮。`--analysis <真实分析JSON>` 仅为候选回放，不能记作当次模型检测。

三源 720p/30fps 色块与 440/880/660Hz 验证鼠标换轨、全未锁轨快捷键、源交接、空白、暂停/重播和音频单份贡献；32 秒生产导出以 320×180/10fps 检查数据链，不能用来代表长 1440p 实况吞吐。`--long-play` 另对真实工程从零播到整个 graph 尾端；`--real-only` 是真实初次载入/首段 seek 的短诊断。保存重开、批量一次撤销、原生 mpv 图和导出回执一并保留。

`--real-only --detect` 跳过合成核心流程，单独验证真实检测、候选试听、批量编辑/保存及V2实际剪口的4秒生产导出。剪口在应用后重新计算，不能用任意未剪区间冒充。`tmp/studio-multisource-20260928/verify_seam.py` 独立读取原FLV两侧，用原48k采样（避免8k重采样产生亚采样相位假失败）比较PCM相关度，视频按原60fps邻帧检查；这是内容/源映射门，不是逐像素或人工听感认证。

新增底层 `test_studio_multisource_edit.py` / `test_studio_speech_cut.py`；深源 1500s→工程0 的重绑定明确保留两套坐标。Q/W按统一工程区间、跨轨保留音频ID/增益和字幕已知实例、锁定冲突、独立音乐、批量区间倒序与过期任务围栏分别断言，不仅检查最终时长。

实际长素材分析/应用证据保存在 `tmp/studio-multisource-20260928/real-analysis/` 和 `real-15min/`；后者是最新工程所用第二段 FLV 的 900s 原素材序列，不是把 447.204s 工程称为15分钟。试听 WAV 依次为原剪口两侧完整声音、0.6s分隔和实际压缩后接缝。程序只验证 PCM 拼接，不声称人工听感或零吞字。

## 2026-09-28 视频时间轴编辑

`scripts/verify_timeline_edit.py --output <新tmp目录> [--exe <独立候选EXE>] [--user-project <只读原工程>] [--scale 1.25]` 从正常Studio入口在私有Windows桌面执行QWindow鼠标/快捷键事件。输出内复制工程；源素材只读。`--scale`仅改测试进程Qt缩放，不改显示设置。60分钟合成源用红/绿/蓝画面及400/700/1000Hz标识原0–30/30–50/50–60分钟；Q/W与两刀+普通Delete+间隙Delete两条路线分别验证。完整导出是1200秒、320×180、2fps；真实FLV使用编辑后410–412秒I/O短片、320×180、25fps。低分辨率合成基准不等于真实60分钟4K吞吐/听感验证。

截图分为Qt窗口和mpv原生画面；数据断言、生产导出回执、送往设备前PCM分别保留。外部FFmpeg全文件解码、帧颜色、音频FFT核验由`tmp/timeline-edit-20260928/source-gui-r7/independent_media_verification.py`执行，不能以导出按钮成功代替成片检查。`--baseline <入口timeline文件副本目录>`只回放旧鼠标事件处理器，证明V1水平无提交及V2剃刀未接通；不冒称旧EXE整体验收。

定向回归新增`tests/test_studio_clip_edit.py`和`tests/test_video_timeline_gestures.py`，用现有`run_isolated_tests.py`/`run_test_suite.py`逐文件离屏执行。若Qt fixture直接替换media/sequence，须同步primary graph并排空初始化单次回调后才测编辑。禁止通过放宽剃刀零seek/一次命令一次seek/无额外进程的断言掩盖结构刷新问题。GUI和构建必须串行，候选dist与work目录须独立。

## 2026-09-27 工程隔离和冻结 Setup

`scripts/verify_project_isolation.py --output <新tmp目录> [--exe <实际EXE>] [--user-copies <tmp工程副本目录>]` 在私有桌面检查边界发布者绕过 GUI 登记、旧画布 source/snapshot、连续工程切换、同媒体/同id、空工程和实际工程副本。按 mpv native 截图及源内容归属检查，不能把所有非空 overlay 当作旧字幕。`--baseline <本轮入口twobyteasr副本>` 只回放两处旧生命周期方法，失败像素证据必须保留。

安装验收：真实 Setup 使用 `/AUDIT=1 /VERYSILENT /NOICONS /DIR=<tmp安装目录>`；安装内容逐文件 SHA 对照净化载荷。`verify_project_isolation.py --clean-machine --exe <安装目录/2ByteASR.exe> --output <安装目录/tmp/新目录>` 强制空 profile、仅 Windows 系统 PATH、从安装目录启动；审计输出必须位于该 cwd/tmp 内。再在安装后的 EXE 走 normal-ai 导入/采用/编辑/重开/导出，不访问开发者密钥或发起模型请求。升级/卸载验证使用自建模型/工程/设置哨兵文件，独立审计卸载记录最后清除。此方法是同机隔离验证，不能称为已测试另一台电脑。

## 2026-09-27 主题采用、直接缩放与本地精修

`scripts/verify_normal_ai_entry.py --verify-usability --isolated-desktop --settings <tmp设置> --import-theme <theme.json> --workbench-ledger <保存候选ledger> --verify-restore --wait-web-proxy --cue-seconds 6 --output <新tmp目录> [--exe <独立完整包EXE>]` 在独立配置和私有桌面打开正常Studio，点击已保存真实候选的采用按钮，不再追加应用点击。附加验收经真实QWindow鼠标事件拖动角点/移动、Undo/Redo、普通本地精修对话框、11次前后seek、重开后再seek，以及常规改字、保存、播放与生产导出。来源明确为本地保存候选回放，模型请求为0，不冒称新增生成或人工验收。Qt截图不能证明原生mpv层，必须同时检查native截图。

`scripts/verify_theme_usability_performance.py` 比较原稿HTML、同一修订作品HTML和修订作品透明缓存，以真实到达帧与保持旧帧重建正常速度影片；记录更新间隔、中位/p95/最大值和首建成本，不能换称物理显示器FPS。ProRes4444对照验证透明与不透明alpha、编码时间/体积/完整解码。pose/coverage门与strict_pixel_equality分别记录，clip抗锯齿差异不能被总passed掩盖。

最终证据：`tmp/theme-usability-20260927/{source-final,exe-final,performance-final,artwork-motion-r2,build}`；保留首次失败探针与严格像素比较结果。测试应分进程运行PySide文件；`test_studio_style_controller`的两条默认scope断言在入口基线也失败，基线回放见`baseline-test-results-r3.txt`，不宣称全仓库测试通过。

## 2026-09-23 工坊任务语义 / E播放头编辑 / 完成提醒

`scripts/verify_workshop_playhead.py --output tmp/<新目录> [--exe <独立完整包EXE>]` 创建6秒720p静音合成媒体，通过正常quick_start/冻结入口，实际Space→E→编辑/撤销/空白，warm/plum五模型与窗口缩放，然后按钮触发真实生产压制及全解码；42项结果和截图在runtime.json旁。TWOBYTEASR_TEST_ROOT在导入应用前设置，禁止外网；程序化通知仅确认成功调用一次，不代签人工听音或系统气泡呈现。请求760px高度在当前宿主实际为1049px，结果记录实际尺寸。首次窗口截图应在布局稳定后采集；文本是否截断按实际列宽heightForWidth，不能用默认sizeHint误判。13文件161项定向测试见[完成计划](exec-plans/completed/2026-09-23-workshop-playhead-completion.md)。

## 2026-09-22 封面字体与日常提升

`test_cover_fonts.py` 5项验证中文family/英文身份、系统/用户字体目录及集合、坏文件隔离、空搜索不改文档、真实QRawFont字节、模板与PNG重开一致。连同既有字体契约7项、编辑器9项、本地流程8项及手柄/PSD19项，共48项分别通过。两份Qt文件合跑在退出阶段heap错误，已按约定拆进程，不计合跑为成功。

`TWOBYTEASR_TEST_ROOT=<绝对tmp输出>` 下运行 `--cover-font-self-test <同一输出>`，只创建offscreen控件，不控制桌面；输出字体文件身份/模板/PNG 8项及warm/plum离屏图。它检查冻结候选和日常根入口实际转交的子程序身份，不代替屏幕交互。字体清单来自注册表与文件只读元数据，不调用GDI全库枚举。用户本轮已明确授权接入日常入口，旧包完整保留；早前禁止替换日常入口的限制被此授权替代。

## 2026-09-22 本地封面与模板

本轮以用户最新“只保留本地简易编辑”为准，取消 GIMP 选择页；上一轮 `test_cover_gimp_optional.py` 的入口预期被 `test_cover_local_workflow.py` 替代。通过既有隔离 runner 的 8 项本地流程、21 项手柄/PSD/旧模板库、9 项编辑器回归，共 38 项。覆盖三入口、无进程/网页启动、八手柄两种缩放模式及撤销、数值比例、模板完整图层/素材恢复、失去原素材仍可打开、母版不被普通保存覆盖和元数据失败保留。当前帧路由用取帧替身，不冒充新增真实视频解码证据。

warm/plum 编辑器与模板页在 Qt offscreen 下使用现有应用字体渲染并本地查看；不控制桌面、不改显示、不启动 GIMP、不外传图片。独立 0.2.3 候选只做静态 Build Truth 和资源核对，实际屏幕交互待用户：**制作封面 → 当前截图 → 加图并等比缩放 → 保存为模板 → 选择模板 → 保存/导出**。证据位于 `tmp/local-cover-20260922` 和候选父目录 `verification`。以下 GIMP/Photopea/物理显示验收均是历史说明，不是本轮执行要求。

## 2026-09-22 可选 GIMP 有限验证

遵守本轮用户限制：只用 `scripts/run_isolated_tests.py` 在 tmp/QT_QPA_PLATFORM=offscreen 检查，不运行旧桌面验收矩阵、不启动 GIMP、不改显示/网络/ACL、不外传图。`test_cover_gimp_optional.py` 12 项覆盖三态/选择持久化/失效恢复/专用工作区/显式启动边界/当前帧与待打开文件/文档关联/重连/主题；`test_cover_gimp_library.py` 2 项、`test_cover_editor.py` 9 项、`test_cover_library.py` 与 `test_cover_transform_psd.py` 29 项通过。涉及进程边界的测试使用替身，不冒充真实 GIMP。

宿主 warm/plum 离屏图本地查看（初次缺字体渲染未采用，注册已有应用字体后重新渲染）；不代表当前物理屏幕或原生 GIMP 图形验收。现有官方 3.2.6 PE 与 toolrc 只读确认，生成5显示/40隐藏工具配置。Build Truth 及15项资源哈希核对独立候选，确认不含完整GIMP、日常三个入口/身份文件哈希未变。证据 `tmp/gimp-optional-20260922` 及候选父目录 `verification`。本轮图形验收仅留给用户“制作封面 → 选用 GIMP → 选模板 → 换图改字 → 保存/导出”；旧R7结果单独归属，CLIP_MAPPING未复验。以下旧验收脚本不是本轮执行要求。

## 2026-09-21 GIMP 本地封面（按用户要求停止继续验收）

`scripts/verify_cover_gimp.py --project <工程副本> --output <新tmp目录> --exe <候选EXE>` 走真实 Studio 默认入口和 GIMP 活文档桥。设置 `TWOBYTEASR_COVER_STUDIO_REGRESSION=1` 才追加取帧、播放和短片范围回归，避免重复无关长导出。脚本的 `--dpi` 仅控制 Qt，不能当作原生 GIMP/Windows DPI 证明。原生鼠标/GTK文件对话框/IME须单列证据，人工协助也须写明。

R6零网络能力 AppContainer22项通过（宿主/插件实测TokenIsAppContainer及出站10013）；R7正常运行26项通过、第27项短片预检CLIP_MAPPING失败。原始结果都随 `dist/cover-gimp-delivery-20260921/验收证据` 保留，不以通过数量隐藏失败。构建指纹无差异；格式矩阵与Photoshop往返另列。用户最新指令结束补测，150%/完整低倍率矩阵/关闭取消/IME组合及最终根入口重验未覆盖。当前运行包与日常旧包不同，查阅 [GIMP说明](integrations/GIMP_COVER.md) 后再选择入口；不要依据旧Photopea验收推断GIMP结果。

## 2026-09-21 主题连续表面与实际节目

`verify_normal_ai_entry.py --cue-seconds 1.5|3|6 --import-theme <原件> --exe <根入口>` 先安装TWOBYTEASR_TEST_ROOT再导入应用，isolator可预建config，创建目录须幂等。实际seek/压制采样按cue内部比例，不能把固定1.75秒当1.5秒字幕的中点。导入不调用模型，仍走普通预览/采用/播放/保存/重开/导出路径。检查result之外，要核对最终EXE身份、完整解码与源主题hash；时钟采样可暴露初始缓存帧交接，不可只凭passed断言无首帧跳变。

木刻诊断须按固定文字区域保存连续1.5/3/6秒全部帧，对ink-sheen、main纹理、press-light单项及联合消融，保留阴刻滤镜；不使用全画面MAE或少量关键帧代替。原始帧与编码后字区分别测量，连续差仅是定位辅助。新服务载入/空首帧/首次可见PNG/持续请求/真实播放分列，清楚声明是否清OS缓存，不换算显示FPS。最近证据tmp/theme-event-20260921及dist/ai-theme-event-delivery-20260921。

## 2026-09-21 封面与统一隔离

本轮 Photopea/PSD/模板入口使用 `scripts/verify_cover_workflow.py --project <只读工程> --output <新tmp目录> [--exe <EXE或根启动器>] [--dpi 100|125|150] [--studio-regression] [--recover-from <上一轮验收目录>]`。默认正常 Studio 全流程；`--studio-regression` 只追加一次返回取帧/播放/2.5秒范围导出，避免三 DPI 重复长导出；`--recover-from` 在新进程只复制自包含库/草稿，不复制原导入图片。Qt 文件对话框、鼠标/键盘/输入法事件在实际窗口执行，Photopea 画布几何只读 DOM 用于定位真实原生控制柄，不删除广告/品牌。

新脚本通过测试专用 `QT_ENABLE_HIGHDPI_SCALING=0 / QT_FONT_DPI=96 / QT_SCALE_FACTOR=目标比例` 固定多屏基准，并核验实际 devicePixelRatioF。原脚本 `/175` 换算依赖单屏原生比例，不能直接据参数认领三档 DPI。旧 `verify_cover_editor.py` 对旧工具栏的断言不适用于重排后的入口；本轮完成证据以新脚本实际明细为准。Photopea 首次联网与已加载后的 PSD/模板操作耗时分开，不称物理冷盘或全网络性能保证。

新验收必须先设置绝对 `TWOBYTEASR_TEST_ROOT=<workspace>/tmp/<本轮目录>`，再导入应用。包初始化统一隔离 LOCALAPPDATA/APPDATA/TEMP、稳定配置及所有显式组织/应用 QSettings（独立 INI 命名空间），Windows spawn和冻结/root入口继承；无Qt的独立角色仅安装文件/环境边界。`scripts/run_isolated_tests.py` 自动创建隔离根，离线网络守卫仍启用。不要仅依赖 QSettings.setDefaultFormat 或改 APPDATA。普通启动不设置该变量，仍保存用户自己的选择。

先用 `scripts/snapshot_cover_preferences.ps1 -Output <tmp路径>` 记录相关真实键值/位置及现存配置白名单/哈希，末尾逐键对照；不输出密钥，不追认历史未知配置。`scripts/verify_cover_editor.py --project <只读原工程> --output <新tmp目录> [--exe <真实EXE>] [--dpi 100|125|150] [--sustain-seconds 120] [--long]` 复制输入后走生产 Studio。普通模式实际按钮/鼠标/Qt文件对话框/逐行输入法事件；长工程模式比较封面前后真实seek确认、起播及资源，未起播记录为 unresolved，不冒充全绿。DPI 参数在本机175%原生缩放基础上生成目标比例，并记录实际 devicePixelRatio。

`verify_cover_theme_bounds.py` 校验完整装饰的离线测量/重叠/高清取帧。视觉检查必须同时看编辑器和实际PNG/JPEG，几何/文件成功不能代签用户审美。短/持续/长工程、首次进程/重复资源分别报告；无清OS缓存时不可称物理冷盘benchmark。

## 2026-09-11 预设/生产压制真实回归

`scripts/verify_preset_export.py --project <只读来源副本> --presets <原始预设副本> --output <cwd/tmp目录> [--exe <独立包>] [--export-mode native|advanced]`从正常Studio入口走current/selected/speaker/all、重复应用、缺失字体提示/undo、保存重开、真实57.55秒生产输出。审计修改一条为15CJK并引入第二说话人；交付原文另使用同入口且保留原cue内容。不能只读result.passed：必须完整解码音视频、核对尾PTS/音频hash，并检查活动字幕成片像素。旧HTML透明MP4曾通过文件校验，已经撤销成功判定。

`test_web_caption_pixels.py`使用真实LIVE/Remotion浏览器，验证四指定文本、原90px/900、全cue首尾、半尺寸预览单次换算、窄框不缩字、透明层在生产预检失败；`test_ass_font_units.py`使用实际FFmpeg与同份OTF验证字体选择和墨迹。定向126项逐文件通过，扩展失败与基线复验见[本轮证据](reports/archive/2026-09-11-preset-export/README.md)。最终包Build Truth548输入/277编译模块零差异；三份冻结全片各3453帧、20cue保持段有像素，源音频decoded SHA不变。此处不声称复现用户七字换行或覆盖全部预览worker重启情形。

## 2026-09-11 字幕材质与真实档案导入

`tests/test_material_font_stack.py` 检查数字字体名引用与两份Cubic资源；`test_theme_motion.py` 检查有界repeat/yoyo、steps和纹理位移；`test_material_draft_validation.py` 检查实际正文/装饰副本与GSAP真实目标绑定。运行PySide6回归时同时将LOCALAPPDATA/APPDATA指定到tmp，Qt设offscreen。

`scripts/review_balatro_material.py` 输出无字、多背景、保持前后字面像素与computed font；`verify_motion_spec.py --theme <theme.json> --output <tmp目录>` 验证短句/反向seek/六生产帧；`verify_motion_video.py <目录> --background <本地背景> --name <名称>` 实际编码并解码六帧比较。HyperFrames由`verify_theme_hyperframes.py`装入同一GSAP/字体屏障，完整check须保留layout及contrast。

`verify_balatro_studio.py --themes <A/B/C根目录> --import-flow --output <tmp目录>` 必须走“导入档案”并等待APPLIED，再静音短播/原生录制；加`--exe <独立包>`验证冻结入口，不能用直接_apply主题代替导入。`verify_visible_playback.py --mode placement --theme <theme.json> --seconds 3 --captions web`及`verify_saved_placement_export.py <前一run目录>`验证位置、保存重开与生产导出。字体二进制及许可加入Build Truth源码清单，避免只验Python/JS而遗漏实际字体。

## 2026-09-11 字幕静态规格与短运行

`verify_caption_runtime.py --mode style|review|review-edit`在tmp隔离正常Studio入口；style固定长句180px、5预设各5秒静音、暂停/首帧/1s/3s/seek/replay/真实重开，检查真实前景Alpha高度，不能以计划中的line_count=1代替实际像素。review-edit真实编辑器Enter30次，普通Enter必须提交并前进；切行统计与视频seek完成分开。`verify_caption_export.py`输出3秒生产成片与hash；`verify_saved_placement_export.py`另验证Web真实保存位置。

`run_caption_design_trials.py`仅对明确授权的具名Provider外发；同common输入、并发2、89秒上限，原始响应在校验前保存。`render_caption_design_trials.py`用实际Chromium全图/1:1裁片，schema和审美门独立，静态单行/字体/Alpha/脚本验收不能替代Studio/导出。`quick_start.py --caption-provider-self-test <tmp目录>`（冻结同参数）离线验证字体、规格编译、DTO与偏好回读8门，强制禁止网络。

## 2026-09-10 四回归有界验收

`verify_speaker_workflow.py`包内/源码正常入口新增“可见顶层窗口只有主HWND”硬门与7.8秒静音播放保护；`TWOBYTEASR_P0_COLD_ONLY=1`仅冷启+快捷键编辑/关闭，3次各31门。`verify_speaker_layout_headed.py`以FontMetrics/minimumSizeHint/QSS padding核对全表、真实截图，175%/100%/150%有效78/79/79门。多屏不同DPI时先将测试窗口绑定主屏再以实际DPR断言，不把QT_SCALE_FACTOR当实际DPI；实屏必须验证HWND归属。

`verify_viewport_lod_headed.py`仅一个30秒真实视口与31.8–35.6秒，记录离散LOD、精确请求/PTS、粗图即时保留、细图补齐、取消、GUI事件与缓存。测Python/PyAV后台吞吐时采用processEvents+Python短sleep显式让出GIL；反复QTest.qWait会把测试线程持锁造成的等待混成产品慢。真实滚轮仍用Qt事件，不能用内部setter冒充交互。

`verify_handoff_headed.py`等待整个StudioReadiness完成，验证当前项目自动可撤销收口、真实mpv sub-text/屏幕、生产自动保存和SRT/ASS。仅暂停seek，无长播放。原生ASS没有HTML DOM，应报告厘秒事件与首次消失的实际视频PTS，不虚构亚帧节点销毁时间。证据与失败保存在tmp/studio-four-regressions。

## 2026-09-10 已确认双主播与内嵌快捷键

`verify_confirmed_speakers_headed.py`从真实源工程/缓存只读创建显式验证副本，通过现有管理按钮、QWindow真实鼠标打开S02/S03下拉并选择main，其余保持待确认；实际应用与保存按钮、异步切换工程后重开、Undo/Redo、分轨SRT及哈希门。不能混合QWidget/QWindow鼠标；重开必须等待project_path改变且持有旧对象引用，不能只比较可能复用的Python id。

`verify_speaker_workflow.py`现验证内嵌快捷键冲突/修改/重置/保存/取消，V1/V1+V2暂停/播放打开前后关闭实屏，以及L状态；所有短场景静音≤10秒。由隐藏启动器运行时Windows可能拒绝前台激活；审计仅对自己的测试HWND用SetWindowPos临时置顶（不重建句柄），每张图以WindowFromPoint/GetAncestor验证属于Studio再检查视频ROI。`workflow-r1`的Premiere截图被明确作废；`workflow-owned-r2`为183项含归属验证的有效证据。UI像素结论须亲看截图，不能只看统计。

## 2026-09-10 说话人/拉伸/临时倍率定向验收

`scripts/verify_speaker_recovery_headed.py --project <原工程> --cache <原MOSS缓存> --output tmp/...` 只读源工程/缓存，生成候选工程及明确标记 SIMULATED 的 S03/S06 两轨试验，不能据此认领真人。核验全部标签、文本样式复用、Undo/Redo、autosave重开和一次静音2–4秒1×试听。所有写入在tmp。

`tests/test_timeline_resize_feedback.py` 使用统一 QWindow 的 QTest 按下/移动/松开入口；混用 QWidget 按下与 QWindow 移动会导致测试鼠标状态不一致。按实际 `devicePixelRatioF()` 断言100/125/150%，不能把本机175%系统缩放下的 QT_SCALE_FACTOR=1 记成100%；本机校正因子分别为1/1.75、1.25/1.75、1.5/1.75。75项覆盖两种zoom、内外2/6/10逻辑像素、上下/中部、窄块、锁定、Undo/Redo/保存和吸附hysteresis/Alt/最小时长。

`scripts/verify_speaker_workflow.py --output tmp/... [--exe <独立包>]` 经正常 quick_start/frozen 主窗口入口，固定现有静音V1/V2素材、音量0、封禁外网、禁自动Provider探测；每个L场景小于15秒。验证实际倍率进入、暂停/普通重播/EOF/seek、手动倍率、音频进程确认及顶部既有功能，不测FPS或改变视频/音频引擎。V2需要等新工程readiness完成和暂停缓冲就绪；旧场景只检查路径+旧READY会早于新媒体加载。

## 2026-09-10 Stage9有界验证

`tests/test_stage9_provider_snapshot.py`、`test_stage9_cache_and_budget.py`、`test_stage9_production_path.py`、`test_stage9_http_diagnostics.py`覆盖快照、生产入口、文字/缓存、queue及回环HTTP故障。现有Provider/服务/预检回归一起为99项。旧预检fixture现在每例激活独立RuntimeContext，并禁止真实网络；不要仅mock旧polish_llm_settings绕过新解析器。accuracy_consensus两项既有本地切分失败保留，不算新路由门失败。

`scripts/verify_stage9_snapshot.py --mode inspect|longest|all|cache-only --settings <只读应用配置> --polished <现有缓存> --output <cwd/tmp目录>`。源码配置与冻结应用配置可能不同，必须记录来源。只允许DeepSeek HTTP、并发1（上限2）、每场90秒取消，诊断每批一次尝试；cache-only显式禁止HTTP。当前受控Stage9真实8次请求已用完本轮验证范围，不重复云端请求。

`2ByteASR.exe --asr-provider-self-test <cwd/tmp目录>`在GUI/音视频初始化前运行包内无网络夹具，验证旧CLI配置不污染Stage8/9、原文及第二次cache0请求。源码入口为`python quick_start.py`同参数。它证明包内代码路径，不冒充真实EXE全链ASR或真人验收。Build Truth另跑`verify_studio_build_truth.py`静态核对所有原文件和归档模块。

## 2026-09-10 真实可见帧与短测

`scripts/verify_visible_playback.py --rate 4 --seconds 20 --captions web --capture wgc [--recover] [--exe <独立包>]`从正常入口导入双1080p60静音诊断素材，画中画同时可见。WGC直接GPU→NVENC编码后按两层屏幕条码去重；禁止以timer/ACK冒充可见fps。GDI仅为受采样速度限制的下界，记录采样空档；两次BitBlt会额外等待桌面刷新，不能据此认定产品降帧。单场15～30秒、性能组≤约3分钟；不再运行10分钟音频测试。启动追踪、配置和工程均显式指向每次tmp目录。

`--mode filmstrip`用20分钟静音素材做约20秒滚动/缩放/裁切/移动/重开；变速映射为明确数据夹具。重开必须先切换另一工程，断言对象真的换新，不能把原缓存计数当作磁盘重用。`--mode placement --theme <真实主题JSON>`发送实际鼠标拖动，验证15项位置/播放/seek/撤销/重开/HTML；实际视频必须再走导出工作区。中部placement的导出校验按文字实际ROI，不能继续强制底部。详细证据见[完成计划](exec-plans/completed/2026-09-10-visible-playback-filmstrip-theme-v2.md)。

## 2026-09-09 双轨与主题恢复

`scripts/verify_dual_track_recovery.py --mode playback|endurance|theme [--exe <独立包>]` 经正规 quick_start/frozen 入口及现有tmp隔离守卫启动。playback/endurance从空工程以真实Qt拖入红蓝两素材（预先生成于tmp/dual-track-provider-recovery/media）；轨道头、时间码、播放、倍速、皇冠和显隐均发送真实控件事件。导入会自动播放，审计按实时paused状态点击，不能盲切。倍速popup打开后导航键必须发给view，并核对其选中行；每步同时断言widget、PlaybackClock和音频effective_rate。旧r1审计把0.5×标成4×的结果无效。endurance连续602秒；theme的Provider错误/310秒年龄为显式fixture，不能声称真实Provider等待或成功。

`--project <已复制工程>`复现用户选V2默认路由；`--ablation audio-off|web-off|waveform-off|basic`只在测试实例做消融。`--unmute-owned-session`仅测试本轮音频子进程的Windows会话，记录原mute值并恢复，不改变系统/会话音量。音量混音器外部变化会改变WASAPI响度，应同时看session volume和440/880Hz相对谱噪声；禁止仅内部PCM或固定响度门替代真实输出判断。原生PNG可能16位，读图时可另存8位副本，保留原图。

输出在tmp/dual-track-provider-recovery/runs，包含BuildIdentity、操作、500ms状态、GUI栈、backend.pcm、loopback.wav及退出记录；文件夹路径由脚本输出。新流日志单测显式重定向LOCALAPPDATA/APPDATA，禁止把合成事件写进真实用户日志目录。

WASAPI验收除频谱抽样，还须检查全段逐样本和10ms窗的最长静音。邻近频点SNR不能排除抽样间隙的静音；系统会话音量变到0时，保留原录音并与端点/Windows状态对齐，不能把内部PCM活动当作有声通过。主题应用截图应在cue保持段（例如1.5s），t=0透明入场不提供可见性证据。

> 宣称"修复/完成"前先读本文。分层验收的 rationale 见 `docs/adr/0004-offscreen-qt-test-strategy.md`。

## 2026-09-09 四P0限时短验证

`scripts/verify_short_closeout.py --media <授权录播> --seek-cache <既有索引根> --theme <保存的测试主题JSON>`运行约4分钟V1→V1/V2→暂停/seek/显隐→AI预览；`--exe <新EXE> --smoke`仅约1分钟包内复查。配置/工程均在tmp，禁用自动模型readiness，不重建长视频索引。单字幕时长≤30秒，避免人为违反既有VisualGraph时长契约。首次无效600秒fixture的失败记录保留，不作为产品回归或有效播放证据。

本轮证据：`tmp/four-p0-closeout/headed-/20260909-182023` 225.218秒19门；`frozen-/20260909-183420` 59.953秒11门；`build-truth.json`静态源码/归档一致，`final-identity-startup/`验证修正元数据资源名后的真实冻结身份。第一张冷转LIVE的400ms截图未见字幕，后续原生帧正确；未靠反复调等待时间隐藏该样本。

`tests/test_p0_short_closeout.py`、`test_p0_audio_recovery.py`、`test_p0_shadow_input.py`、`test_p0_theme_retry_ui.py`使用fixture及短真实PCM/子进程；只有`tmp/four-p0-closeout/polar-once/`使用本轮唯一真实grok-4.6请求，275秒无正文，不能计为Provider成功。所有自动执行均<300秒，无全量soak或全矩阵。

## 三层验收模型

| 层 | 回答 | 工具 | 结论效力 |
|---|---|---|---|
| 语义层 | 逻辑/状态机对不对 | pytest + `QT_QPA_PLATFORM=offscreen` | 必要非充分；**不构成 UI 正确性结论** |
| 像素层 | 用户会看到什么 | `scripts/verify_*_headed*.py`（真实窗口 + 像素探针） | UI 位置/样式/动效结论的唯一来源 |
| 打包层 | 用户 EXE 里对不对 | 重建 EXE + frozen 进程内审计（Build Truth） | 对用户有效的唯一证据 |

## 2026-09-09 真实长工程验收

`scripts/verify_long_project_headed.py --media <只读授权FLV> --cues <只读现有工程> --seek-cache <tmp既有无损索引> --mode timeline|followers|endurance|transitions|ai [--exe <独立新包>]`。创建的工程、配置、日志、原生截图全部位于`tmp/long-project/<时间>/`；字幕语料若来自另一录播会明确写入provenance，不能冒充该FLV的识别结果。

- timeline：60轮十分钟pan/scrub、滚轮/Shift/放大pan；粗seek与松手exact计数分开，记录立即点击和自动恢复的首目标帧/首播放进展。
- followers：0/611234/5080167ms、V1/V2/V3及组合、1/2/3/4×共60格；start阶段完整记录公共Clock恢复及音频telemetry，之后另测足够5秒连续播放。endurance在真实开始播放后完整300秒；边界/显隐/热切速见transitions。
- 帧率按每clip的`generation/epoch/PTS`去重原生ACK计数，不能用重复overlay提交或GUI帧率代替。phase窗口限制applied_at，不让截图阶段串入连续播放。V1不走overlay计数，没有指标时标未直接测量。
- Windows进程树/GPU采集仅后台线程执行，避免测量器在GUI制造卡顿；长测不要同时附加py-spy、构建或另一Qt/FFmpeg测试。独立profile属于诊断样本，原始失败保留。
- audit结束只请求MainWindow正常关闭，等待既有close_ready协议，记录audio_idle/cleanup完成且外层进程exit0；禁止立即QApplication.quit越过资源清理。
- ai使用固定原始主题，真实六帧、连续草稿、两入口真实应用按钮、失败/取消/重导入/原子档案；MOV还必须经过实际编码及90帧LIVE比较，源码与包内Node/Remotion分别验收。

## 跑测试

第69轮新增`--scenario reliability|endurance`，冻结用`--exe dist/studio-reliability-20260908-r3/2ByteASR/2ByteASR.exe`。`reliability`记录真实加载阶段、实际Home关闭重开、首zoom/play与连续30次zoom的GUI间隔、18组起播及18组间断PTS/PCM矩阵、G30轮native像素/WinId和暂停锚点。`TWOBYTEASR_READINESS_VISUAL=1`可单独保存Qt加载页，不把截屏耗时混作正常冷启动基准；Qt加载页截图不能证明native视频。自动失败→重试捕图存在竞态，必须核对图中实际标签。

`endurance --seconds 1200 --rate 1 --tracks both --media <授权素材>`以墙钟连续20分钟后再做seek/热切速/尾声和故意持GUI锁700ms。所有缓存/工程/音频审计仍在tmp。设备端PCM由实际隐藏音频子进程记录，`endpoint_pid`必须为子进程真实PID；每秒保存progress，连续段结束先保存checkpoint，避免后续失败吞掉长测证据。WASAPI loopback另存整设备WAV，`scripts/analyze_audio_loopback.py <验收目录>`做对齐/窗口相关/能量分析；不允许把设备提交PCM称作外放实录。

`feedback`现含default、正负gain、mute、solo、linked-trim五种实际MKV解码与preview PCM样本对照；不只测图JSON。`scripts/verify_studio_build_truth.py <EXE> --output <JSON>`核对metadata、源码文件、归档编译模块和Balatro资源。最终证据与已知失败见[本轮报告](reports/archive/2026-09-studio-startup-audio-login.md)。

2026-09-08 新增固定验收场景：`scripts/verify_theme_track_playback_headed.py --scenario live-edit|web-clock|providers|feedback`，加`--exe dist/studio-live-20260908-r1/2ByteASR/2ByteASR.exe`进入真实冻结进程。场景创建tmp隔离工程/设置；provider场景会使用官方CLI已有会话发送测试设计，不点击登录/退出。四场景顺序运行，Web性能期间不要并行构建/导出/另一个headed实例。

live-edit计数区分ASS提交与真正编译cache miss；120指针帧统计输入→Qt paint，阴影要看20组连续原生帧而非静态终态。web-clock冷计时必须等真正Web帧及mpv上传确认，普通ASS首上传不能充数；数值门与功能checks分开判定。`verify_balatro_frames.py`和`verify_balatro_video.py`比较LIVE与实际MOV解码六帧。最终详细证据见[本轮报告](reports/archive/2026-09-studio-live-timing-providers.md)。

Qt fixture必须关闭所有创建的Studio page，包括没有通过公共helper创建的窗口；否则可能“5 passed”之后进程0xC0000409，不能计为文件通过。feedback源码暂停门已有两次波动，见KI-26；一次通过不覆盖历史失败。

```bash
# 每个文件单独进程跑（重要：单进程连跑大量 Qt 测试会 GDI 耗尽崩溃，pytest 127 闪退 / 0xC0000409）
export DASHSCOPE_API_KEY=sk-local-test-dummy QT_QPA_PLATFORM=offscreen
for f in tests/test_*.py; do
  timeout -k 30 300 .venv-main/Scripts/python.exe -m pytest -q --no-header "$f" || echo "FAIL $f"
done
```

- pytest 配置：`pytest.ini`（`testpaths = tests`）；**1649 个测试 / 181 个文件**（2026-09-01 实测收集）。
- 2026-09-01 全量真相（语义裁决轮后）：**164/179 文件全绿**；剩余 15 个文件的分类表见
  `KNOWN_ISSUES.md` KI-11（GDI 崩溃 7 / 环境超时 1 / live 门控 1 / offscreen 几何 3 /
  AI Style V4 fixture 待重建 3——后者裁决为契约演进非产品 bug，重建归发布计划 AI 轨道）。
- 正规入口 `run_tests.bat`（compile 门 + compileall + pytest + 发布卫生门）；发布前必跑。
- PySide6 测试文件开头统一 `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")`（新测试照抄）；
  但 `tests/test_p0_live_*` 两个 live driver 刻意 pop 掉 offscreen 弹真实窗口（其文件头有说明）。
- 禁止在测试中枚举系统字体（GDI abort 源）；需隔离 QSettings / `LOCALAPPDATA` / secrets
  （本机用户环境变量里有真实 DASHSCOPE key——不隔离会被测试读到，见 KI-12）。
- monkeypatch 目标必须是**拥有该属性的模块**，不是兼容门面（`ui.py` / `studio_ui.py` 拆分后符号已分散）。

## 开发环境（`.venv-main`，2026-09-01 实测可用）

```text
.venv-main/Scripts/python.exe   # Python 3.10.11 + PySide6 6.9.2 + pytest 9.1.1 + PyInstaller 6.22.2
```

依赖来自 `requirements-main.txt`（刻意不含 ASR 引擎/torch——模型运行时按需另装）。
若需重建：`uv venv .venv-main --python 3.10 && uv pip install --python .venv-main/Scripts/python.exe -r requirements-main.txt`
（moss 第二环境按 `scripts/bootstrap_install.ps1`；锁文件 `dependencies.lock.json` environments 段）。

MOSS 第二环境按 `scripts/bootstrap_install.ps1`（或 repair 脚本）建；环境探测/修复逻辑在
`twobyteasr/environment*.py`，preflight 分 fast/deep 两档。

## Headed 像素验证模式（样板：`scripts/verify_p25_3e_windows.py`）

2026-09-08 Studio二次反馈：同一脚本加 `--scenario studio-polish`，冻结加 `--exe dist/studio-polish-20260908/2ByteASR/2ByteASR.exe`。34项覆盖五主题自绘/复用菜单/真实字体像素、连续10ms鼠标输入下的mpv文字位移、单轨/多轨提交和撤销、取消、未发生额外ASS编译、填充工程库两状态/实际打开；8个主题SVG另做包内字节对照。
最新源码 `tmp/theme-track-playback/headed-/20260908-132921/`，冻结UI `frozen-/20260908-133837/`，冻结原反馈 `frozen-/20260908-134010/`。Qt截图只用于UI；mpv截图验证实际媒体字幕，避免把Qt抓不到Direct3D当黑屏。窗口事件+80ms HWND采样仅为排查辅助，不能证明不存在单帧全窗闪黑。
本轮15文件123项定向通过，证据`tmp/studio-polish-regression/`（最终拖动文件复测`final-drag.log`）。正规入口编译通过、2项既有accuracy_consensus断句期望失败，随后无进展90秒取消，仅收割该入口子树；发布卫生仍有旧备份/round46的3项问题，证据`tmp/studio-polish-release-entry/`。

2026-09-08用户主题/轨道增益/播放反馈：`scripts/verify_theme_track_playback_headed.py`生成隔离的1080p60+4:3+16:9三轨AAC素材。无参数验源码，加`--exe dist/feedback-20260908/2ByteASR/2ByteASR.exe`验冻结包；自动隔离配置/工程、跳过首次向导并打开fixture，普通用户启动不受影响。
固定`feedback`场景检查五主题/隐藏Studio显现、真实适配下拉与mpv像素、G与文字输入、撤销/保存重开、1×/2×首尾PCM、暂停恢复/热切速/seek以及实际成片−12dB频率幅度。结果与图片在`tmp/theme-track-playback/headed-/`或`frozen-/`；音频PCM是提交给QAudioSink的字节，不是外部录音。

- `QT_QPA_PLATFORM=windows` + 固定 `QT_SCALE_FACTOR`（避免 DPI 漂移）
- `LOCALAPPDATA` 重定向到 `tmp/<主题>/local-<pid>`（不碰真实用户数据）
- 像素断言用差分 probe（`scripts/overlay_diff_probe.py`：mpv overlay 实际渲染位图 vs 期望区）
- 产物（截图/JSONL）写 `tmp/`，不进仓库根
- `QWidget.grab()` 拍不到 mpv 原生子面 —— 需 PrintWindow + Qt-overlay 合成；无边框窗口对 UIA
  不可定位 —— 所以是 headed harness 而非"模拟点击"

## Build Truth（打包验收，P9A-R1 固化的硬规则）

1. `scripts/build_desktop_exe.ps1 -Clean` 重建 `dist\2ByteASR\2ByteASR.exe`。
2. 在 **frozen 进程内**跑审计（EXE argv 自动开跑 + `twobyteasr/p9a_r*_packaged_audit.py` 模式）。
3. 每次冷启动写 `%LOCALAPPDATA%\2ByteASR\logs\build_identity.json`；设置→关于 可核对 Build ID。
4. frozen 形态的 settings/模型根在 `%LOCALAPPDATA%\2ByteASR`（`runtime_paths.json` 发现式指向既有模型树）。

### 播放/视频图/恢复验收（2026-09-08）

- `scripts/verify_pipeline_hardening_headed.py` 自建12秒三轨素材，隔离QSettings、APPDATA/LOCALAPPDATA与工程库；验证1×/2×、双向seek、混合纳入V1、Ctrl+Shift+P复制、隐藏停采样、片段离场与关停回收，并输出四主题截图到`tmp/pipeline-headed/`。视觉由GPT/Codex直接读图，用户已停用agy。
- EXE沿既有`studio_acceptance_audit`的临时目录守卫，设置`TWOBYTEASR_ACCEPTANCE_SCENARIO=pipeline`选择固定流程。`TWOBYTEASR_ACCEPTANCE_DIR`、`TWOBYTEASR_STARTUP_PROJECT`及APPDATA/LOCALAPPDATA必须位于同一`cwd/tmp`验收目录；argv传入复制的三轨工程，`TWOBYTEASR_STARTUP_OPEN_STUDIO=1`、`TWOBYTEASR_SKIP_FIRST_RUN_WIZARD=1`。不得对真实工程运行此审计。
- `pipeline-acceptance.json`记录EXE BuildIdentity、播放样本、seek确认后的全时钟/解码状态、三轨恢复、0.5秒实际Native成片、关停回收。截图须等待主时钟seek确认和对话框排版，不能只等次视频到帧；`QWidget.grab`黑色原生区域须配合mpv截图判断。
- 针对此批的18个文件132项测试按文件隔离，证据`tmp/pipeline-test/`；新增解码/真实导出/保存故障/诊断设计四文件22项。未将整仓单进程pytest视为可靠验收。
- 若旧EXE占用dist，直接用PyInstaller的独立`--distpath`/`--workpath`构建并交付独立目录；移动前确认占用，PowerShell设`$ErrorActionPreference='Stop'`，移动失败后不得继续清理。2026-09-08首次清理中断触及59个旧资源，已依旧COLLECT清单恢复并逐文件比对；旧清单缺失数0。

历史教训（勿重蹈）：源码层 PASS 对用户 EXE 无效（GROK_P9A 轮整轮结论被推翻）；
frozen 里出过 DLL 冲突、numpy `.pyd` 缺失、`finally: import torch` 吞结果、editable 路径断裂。

## 证据分级与措辞纪律

- 自动化验收默认 `real_user_click=false`；`USER VERIFIED` 是独立门，真人观察优先于自动化结果。
- 报告/plan 里写验收结论时必须注明验证层（offscreen / headed / frozen / 真人）。
- 性能结论用 T0–T6 稳态口径（command-to-quiet），同步回调返回时间 ≠ 用户感知时间
  （P7.1A 的 10ms 与 P7.1B 的 417ms 之差）。
- 性能开关改动：验证真实墙钟（多素材），不只看单阶段速度；新并行必须有串行回退对照。


2026-09-09 r8验收口径：Web操作必须匹配worker/content/configuration/seek generation/目标cue时间的不可变native ACK；仅调用_publish_web_live_frame或通用overlay-visible不能记成功。连续每倍率5秒；30次暂停编辑/seek另有200ms门。首次页与暖变化分别计，不择优删除失败。真实按钮导出180帧时，verify_theme_video_all_frames.py --actual-props使用导出线程捕获的props，ffprobe核对尺寸/帧率/帧数且全部解码帧计数一致。透明MOV逐帧相符不等于最终合成MP4逐帧相符；MP4另需规格与入场/稳定/退场实帧检查。

本轮所有后续长工程共用tmp/long-project/20260909-103751/local/2ByteASR/cache/media/seek中的索引。不要再为每轮复制约11.54GiB索引；用户要求清理后已释放161.54GiB，失败日志/JSON/截图仍保留。测试TEMP/TMP也重定向到本轮tmp目录。


### 2026-09-09 强制收口证据边界

r8已完成一次隔离Home启动并正常exit0；15项定向冒烟及Python/Node语法/审计导入共10.36秒。此后不再运行新验收。r8矩阵183门通过，但五分钟V3最大253.320ms、Web暖操作200ms门及AI初始ACK审计失败保留。4d497a9审计修正未做headed/冻结重验，未入r8；r7实际导出和180帧MOV比较按各自版本记录。见[收口交接](reports/archive/2026-09-09-long-project-closeout.md)。

## 2026-09-10 新主题共用运行时

`verify_motion_spec.py --theme examples/web-themes/snow-slope-look/theme.json --output tmp/theme-review`：实际1920像素正反seek、延迟FROM初态、短cue阅读、硬清除、6张生产Remotion帧对照。随后`verify_motion_video.py tmp/theme-review`生成真实90帧透明MOV并解码6帧，不能仅以renderStill称视频已通过。

`verify_theme_hyperframes.py <theme.json> <tmp目录>`导出相同编译器的CLI宿主；`hyperframes check <目录> --at '0.02,0.1,0.2,0.5,1.5,2.9,3' --snapshots --json`。PowerShell逗号参数必须加引号。0.8.20静态keyframes解析不能展开外部通用MotionSpec编译器；透明主题contrast可能checked=0，须保留限制并查看生产runtime MotionMap/实采关键帧与浅深背景，不得把零检查称通过。

实际交互使用`verify_visible_playback.py --mode placement --real-project <隔离副本> --theme <主题> --seconds 20`，再以`verify_saved_placement_export.py <该run目录>`走生产导出后端。测试音频保持静音；素材包含原始游戏画面不能用ACK数代替可见FPS。

## 2026-09-11 物件字幕验证

`verify_object_caption_motion.py --themes examples/web-themes/balatro-object-motion-20260911 --output tmp/balatro-object-motion/object-check-final`：1920×1080、100/300/500/1500/3000/6000ms；精确0/入场10%、30%、60%/入场结束/保持/退场开始/99%近EOF/EOF双向像素对照、单时钟、Cubic实载、长句安全区。B额外用隐藏美元/隐藏LUCKY的差分像素量出字面中心与间距；不能仅测CSS盒子。无字动效与三种时长的六格图同步保存。

`review_balatro_material.py --themes <目录>`生成无字、游戏/浅/深底、1:1与保持细节。A纸墨只允许低幅度变化，不用“超过4/255的变化像素数”作为三种材质共用审美门。

完整HyperFrames保留主字幕和微文案的对比度/布局检查；桥接器只将已有aria-hidden副本映射为装饰。Cubic美元Range空白导致盒重叠由实际字面间隔≥8px验证互补；币缘圆弧有意裁切单独标记。不得关闭整个contrast/layout模块换取通过。C关机还需实际30fps最后一帧解码见余辉，随后EOF完全透明。

生产端继续使用`verify_motion_spec.py`和`verify_motion_video.py`；原生导入与性能用`verify_balatro_studio.py --themes <旧或新目录> --import-flow --output <隔离tmp>`串行运行，其他渲染/构建任务不可与性能测量重叠。各3.157秒静音，原生帧数和LIVE推帧耗时分别报告，不将30fps成片冒充LIVE帧率。完整命令与本轮结果见示例README。

## 2026-09-12 完整离线回归执行器

`run_tests.bat` 调用 `scripts/run_test_suite.py`，逐文件进程隔离，不设maxfail；每文件JUnit、完整stdout和总result写入新tmp目录。`--files`支持定点selector；目录后缀以hash代替长函数名，避免Windows DLL路径上限。QSettings用独立INI目录，外部socket及真实账号CLI在isolated_pytest中拒绝，显式fake与loopback渲染服务可用。移除继承PSMODULEPATH，让PS5重建系统模块路径。PySide6/NumPy加载应在可访问运行库的权限下执行。performance与实屏验收不得和回归/编码并跑。完整suite与定点retest分别计数，不把增量累计数当完整一轮。
# 2026-09-20 时间轴识别交付回归

`scripts/verify_timeline_recognition_input.py <只读工程>` 生成隔离的 180 秒非连续剪辑及 170 秒重排/重复/变速/空白样本。`scripts/verify_timeline_pipeline.py --project <副本> --output tmp/... [--speaker-source moss|provider]` 只读用户 API 配置和 DPAPI，所有运行状态与结果写入 tmp；真实网络/模型调用需按当前任务授权。

`scripts/verify_timeline_delivery_ui.py --project <结果工程> --queue-result <真实result.json> --output tmp/<新目录> --scale 1|1.25|1.5 [--exe dist/2ByteASR/2ByteASR.exe]` 从正常窗口进入 `timeline-delivery` 包内审计。隔离配置，阻断外网；实际播放/拖放/撤销/按钮导出，保存三语言截图与每次绘制、视口和不同 mpv 帧观察的 P50/P95/max。首段冷启动单列；实际 follow 内调用与异步代理切换区分留痕。重复、变速、空白场景取自工程的真实片段；双轨必须断言实际层数≥2。完成页使用本次真实结果快照，通过按钮打开导出对话框后勾选并写出，而非直接调用 exporter 充当 UI 验收。

最新定向测试按 13 个文件独立 offscreen 进程执行，139 passed；证据 `tmp/timeline-recognition-round/final-tests/results.json`。未运行全库，未提供人工说话人准确率，也未把单轨中位16ms当作全部场景60fps。

## 2026-09-20 渐变、首帧、剃刀与冻结验收门

`scripts/verify_gradient_word_ui.py --project <只读工程> --output tmp/<新目录> --exe <候选EXE> --scale-percent 100|125|150 [--burn-word]` 走正常窗口、实际圆盘/填充对话框/鼠标剃刀。冷/热、两行、新字体和面板改变视口五组连续WGC录屏保留；四秒成片逐帧检测词首像素。多屏必须明确主屏并验证实际DPR，不能用QT_SCALE_FACTOR声明代替测量。QWidget.grab只证明控件，GPU视频使用连续WGC；捕获壁钟映射是近似值，精确成片调度用MP4 PTS。

冻结spec使用optimize=1，**assert会被移除**。包内本轮审计用`studio_acceptance_audit.require`显式抛错，外层脚本独立核对全部checks和子审计，不单看passed字段。关闭只调用正常window.close，由既有close_ready流程退出，不能紧接QApplication.quit绕过异步清理。`export-sync --caption-checks` 的故障门按目标cue身份与每代次最多两次失败检查；阴影只比较WGC视频区域，排除控件数值变化。所有失败轮次保留，不作为通过证据。
## 2026-09-23 发布阻断定向验证补充

`tests/test_release_blocker_*.py` 按文件独立离屏/隔离配置运行；本轮最终65项通过，不是全仓库suite结论。`tests/renderer_resource_boundary.test.mjs` 使用随包Chromium与本地合成HTTP探针（3项），验证精确资源边界和浏览器重启。

- `scripts/verify_release_blocker_renderer.py --renderer <源码或候选renderer> --output tmp/<新目录>`：无系统浏览器配置回退随包浏览器，LIVE/still两次重启、单段/分段MOV完整解码、回环0请求。
- `scripts/verify_release_blocker_timing.py --renderer <renderer> --output tmp/<新目录>`：实际最终MP4冷/热/非零start的9组出现/消失像素门及全解码；不能用仅overlay MOV代替成片时序验证。
- `scripts/verify_release_blocker_candidate.py --exe <独立候选EXE> --output tmp/<新目录>`：正常冻结入口、固定15门、正常close_ready退出。源码模式省略exe。此路径强制offscreen，不是桌面验收。

准确身份、原始失败、基线失败与开放门见 [本轮计划](exec-plans/active/2026-09-23-release-blocker-fixes.md)。脚本会覆盖其隔离输出，务必选择新的tmp目录；不对真实工程/配置运行。


## 2026-09-26 日常Noita与归档清理验收

`verify_normal_ai_entry.py --workbench-ledger <候选记录.json> --import-theme <theme.html>` 可将本地已保存三候选复制到隔离验收目录，通过真实工作台选择/采用，再沿普通编辑、保存重开和导出流程检查；模型调用为0，不冒充远端供应商测试。用 `--isolated-desktop` 和新空的 `--output tmp/...`，保留settings/call-budget隔离边界。

本轮候选与日常根入口各51项、清理后43项通过；实际6秒720p/180帧成片完整解码无错。Build Truth在独立包、提升后、清理后均0差异（863/852/456/7）。证据：`tmp/daily-noita-20260926`，归档/恢复/源校验回执：`archive/2026-09-26-daily-noita-cleanup`。`deletion.json`含首轮锁定失败，需结合`residues.json`和最终`cleanup-summary.json`；不能仅看初轮退出码判断收尾状态。
