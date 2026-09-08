# Studio 登录、首屏就绪、起播音频与增益修复

状态：2026-09-08工程批次已交付；**原验收并非全部通过**。下面逐项核对，未关闭项转[剩余验收活计划](../active/2026-09-studio-reliability-remaining-gates.md)，此计划移入completed只代表本次修复/构建批次结案，不代表真人gate、淡入、长尾及呈现问题关闭。

## Goal
落实本轮用户全文请求：Codex/AGY 登录、真实首屏就绪门、V2 起播、4× 音频和共享音频图、G 黑屏及拖拽、Web KI-25/26；分块提交并构建新的独立 EXE。

## Non-goals
不重做已通过的时间轴手势、阴影、Balatro；不改识别/工程/settings schema。保护旧 EXE、dist-prev-8f242df-prebuild、用户工程/配置/输出/CLI 凭据，不 logout/reset/clean。P1 波形 LOD、组件系统、完整恢复矩阵不展开。

## Acceptance criteria
| 原验收 | 本批次结果 |
|---|---|
| 官方路径/visible参数、AGY无shell/CMD、状态/实体/重入、源码/冻结 | 自动化通过，各23项provider；实际新登录/浏览器/闪窗为真人gate |
| 真实阶段/错误重试/冷暖分开、首交互≤100ms、连续p95≤16.7ms、静态chrome | 数值与功能通过；100–150ms淡入未实现，应用冷构造和加载GUI长帧仍保留 |
| V2首秒PTS/PCM、V2-only/both、seek/resume/cut/rapid、1/2/4× | 源码/冻结129项矩阵通过 |
| 单端点/保音调、共享音频图各语义/预览实际成片 | 通过；五种实际成片各48000样本一致 |
| 4×五分钟、真实FLV20分钟、loopback | 源码300.006s/冻结1200.102s各13项通过，冻结实录240窗最低相关0.989897；最终−186ms观察偏差及真人听感未关闭 |
| G30轮native像素/WinId、拖动修饰键/键盘/重置/取消/undo | 自动化与源码前台图通过；冻结前台DWM图因工具失败/遮挡仍缺 |
| Web阶段可测、p95≤40ms、暂停锚点、保留失败 | 帧间隔门通过，暂停0ms；冻结30操作max254.140ms仍超250ms |
| 回归、冻结独立EXE/指纹、文档与分块提交 | 本轮定向/构建通过；正规全仓未完成、p68同基线5失败、发布卫生3旧问题保留 |

## Current state
运行源码ad3dc5c，最终r3新EXE9533249字节、442输入；源码/冻结reliability129、feedback27、providers23、live-edit102、Web9均完成功能检查。完整指标、失败样本、hash与提交表见[独立报告](../../reports/archive/2026-09-studio-startup-audio-login.md)。其余验收已逐项交接，未把测试集合相加冒充唯一覆盖数。

Baseline `339215a6cc8ad2dbe259c51c390d80f91cf343b4`，feature/subtitle-studio；tracked clean，仅旧备份未跟踪。上一交付运行源码810dad7。本机.venv-main存在。请求的两张UUID截图尚未在附件目录找到；用户文字反馈完整可用。

## Tasks
1. P0-A 登录进程/状态 → 测试 → commit。
2. P0-B 冷启动阶段采样/就绪界面 → headed → commit。
3. P0-C V2起播代际与PTS → 合成矩阵 → commit。
4. P0-D 音频/共享图 → PCM/真实导出/长测 → commit。
5. P0-E G原生画面/拖拽 → headed → commit。
6. KI-25/26帧管线/暂停 → before/after → commit。
7. 回归/冻结验收、构建指纹、状态/架构/报告。

## Verification strategy
.venv-main按文件隔离Qt单测；headed与EXE审计仅用tmp隔离工程/配置，复用verify_theme_track_playback_headed入口并扩展必要场景。原生mpv截图加生命周期证据，不用QWidget.grab证明视频。PCM提交与真实loopback分开。CLI不执行真人OAuth/退出，模拟控制流与只读现有会话真实请求分开。性能串行测量，保留全部运行。

## Findings
- processes.py:484引用不存在的subprocess.SW_SHOWNORMAL，异常在创建进程前发生；Codex login却提前报已打开。
- EndpointEditor._linkify对无链接错误html.escape，QLabel AutoText将实体作为纯文本显示。
- 当前V2生产已为ffmpeg worker（ADR-0007），与本轮请求中的Qt描述冲突；已发可选澄清，建议保留当前实现，独立工作继续。

## Decisions
视觉由GPT/Codex自身评审（PROJECT_STATE用户偏好）；不调用agy视觉评审。已有CLI会话不因新登录失败或取消而显示未登录。

## Progress
- 23:28完成r3真实1200.102秒墙钟，设备PCM1200.164秒、13/13、同端点45880/代际/欠载0；四组seek/三组热切/GUI锁700ms通过。原始回调p95/max10.537/31.843ms，连续Clock/设备观察偏差最终−186ms、绝对p95=174ms，另立待查项。
- 23:29实录分析：1222.5秒WASAPI，240个1秒窗最低相关0.989897；长测中附加6秒浮点全段相关0.999999846、逐秒最低0.999999718，证明本次输出对应，未代签真人听感。只读查到Fosi主音量1%、EXE会话5%，未修改系统状态。源4×旧实录失败样本仍保留。
- 23:30独立坏JSON源码失败页已保持并自身读图：读取工程失败/具体详情/重试/返回同时可见，功能exit0。r3先前loading-error竞态图片仍标无效。
- 最终r3独立EXE已构建：ad3dc5c、442输入，9533249字节、SHA256=6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3。430原始文件/226归档code object/1spec/2Balatro资产一致。冻结230331 reliability129、230451 feedback27、230548 providers23、230631 live-edit102、230524 Web9均通过功能门；Web最终操作max254.140ms略超250ms，ACK p95 28.134/29.137ms达40ms。不能以9/9替代全部数值通过。
- r3于23:08开始独立音频端点真实FLV 1200秒墙钟验收（230806），目前连续进行，最终结果待结束后落盘。加载截图带来的冷启动开销与r2正常基准分开；自动失败页截图捕到了立即重试状态，不能作为失败UI证据。淡入尚未实现、冻结前台捕获缺口和声音人工gate已转KNOWN_ISSUES，未冒充全部P0关闭。
- r2冻结live-edit102、feedback22、Web9均通过。为了补齐用户要求的冻结默认0dB/正负gain/mute/solo/linked-trim实际成片，在feedback增加五个0.5秒MKV与preview PCM对照，源码225641为27/27、每个48000标量样本、相关/RMS比约1。新增普通/Shift/Ctrl、正负clamp、键盘输入/方向键5个真实控件事件测试通过。只扩展固定审计，不改变产品音频图。
- 225904源码loading视觉捕获通过，独立于无截图性能测量；仅QFrame载入界面使用Qt grab，绝不充当native视频证据。下一构建r3包含这两项审计补全，产品行为与r2一致。
- 独立r2构建完成（761b0de，441输入）；429原始文件、225归档模块code object、2个Balatro资源一致，build-truth无错误。EXE 9530654字节，SHA256=4dd3a902a04c07dc2fa7ebdf72af5d2fcc942ef2591595a078a066e4a1625740；旧EXE hash不变。
- 冻结224846 reliability 129/129，first zoom11.930ms、连续zoom p95 10.554ms、1/2/4×播放GUI p95约13ms；冷987.841ms、Home重开406.591ms；G30次原生图与WinId/事务通过。224116首次冻结因Windows辅助工具activate报“foreground window did not report a process id”、等待人工标记超时，非产品死锁；样本保留。冻结桌面裁剪被其他应用遮挡，不作为前台证明。源码215331有效前台截图与冻结原生帧分别标注。
- 冻结225005 providers 23/23，真实High schema 11.471s、Codex schema 11.660s，官方现有会话保持。
- 223614源码最终129/129通过：first zoom76.263ms、连续zoom p95 11.010ms；first play1/2/4×31.689/14.366/13.912ms、连续GUI p95 13.338/13.577/13.015ms；冷957.790ms、真实Home重开430.136ms。PTS原始样本覆盖18起播+18间断矩阵，含先前失败的V2-only 2× rapid。半帧边界/seek/进程回收/时钟/原生键盘共14测试及compileall通过，准备r2冻结。
- 223034最终源码128/129：首次zoom69.721ms、连续zoom p95 10.720ms、1/2/4×连续播放p95 12.996/13.130/12.833ms、暂停0ms，但V2-only 2× rapid单次PTS非单调（PCM单代次且唯一）。停止尚未完成的r1构建，保留工作目录。源码此前把paused也传作seek且清掉seek_token，现保持PlaybackClock显式seek代次、暂停不增代次，同代次跨解码epoch也拒绝PTS回退；所有矩阵补存原始video_samples/decoder_state。
- 新真实ffmpeg测试发现30fps整数PTS 333/367对350ms目标，两邻帧分别被16.667ms容差跳过/阻挡。容差改ceil到17ms，仍只领先半帧，不跳开头200ms。继续相关测试与源码/冻结矩阵。
- 222745：补连续30次缩放后发现p95=23.761ms（222615，保留FAIL），波形密集min/max轮廓关闭覆盖抗锯齿、其余绘制恢复原hint后p95=11.070ms、max12.461ms，首次zoom72.984ms；并未修改波形LOD/内容或拖拽事务。50项定向测试通过（critical-final-tests-r3）。初次新增native单测暴露直接import的循环依赖，metadata先定义、对话框主题延迟import后通过。
- 源码providers 23项（10项登录控制+13项已有功能）、live-edit102、feedback22、Web9功能检查通过。Web222535冷995.355ms，1/2×原生ACK间隔p95=30.056/28.890ms。源码5分钟loopback已做样本分析，但最弱窗口相关仅0.0049，系统混音/源静音/采集不连续不允许以此宣称纯听感通过。
- baseline通过git archive解到tmp独立目录，p68同样17通过5失败，失败名称与当前首次运行完全相同；baseline pytest结果打印后native退出−1073740791。未reset/clean/改原工作区。
- 221853：复用 Win32 MSG/POINTER 类型后源码 reliability 125/125通过；首次zoom完整1秒窗口max83.358ms，1/2/4× first-play max16.985/16.104/13.865ms，连续GUI p95 13.685/13.418/13.252ms。冷808.521ms，真正Home关闭工程→重开403.444ms（就绪任务325.636ms），复用mpv。原生消息过滤器此前每条消息定义ctypes类型，POINTER全局缓存不断积累；外部py-spy在该路径采到大量GUI时间。此前150–194ms失败样本保留，不再把单个Qt timer当成已证实根因。
- 真实provider审计首次被自动审批拦截（未知出站载荷）；逐行证明仅向用户指定AGY High/官方Codex发送两条固定Balatro设计JSON提示后，同一场景重审通过。无素材/用户文件出站、无login/logout。
- 215819独立音频进程五分钟4× PASS：300.006s提交57618048字节=300.094s（含native队列），单代际/单端点，callback max25.687ms，末端requested-source drift−76ms。四组seek、三组热切与人为持GUI锁700ms均持续输出；loopback324.7s已录，含系统其他音频与capture discontinuity警告。不是纯扬声器听感全绿。
- 源码G的前台窗口裁剪已补（215331/gain-False-desktop.png、gain-True-desktop.png），可见彩条视频仍在对话框背后；后者审阅等待期间到EOF但保留末帧，播放初始帧另有native记录。Windows窗口捕获API两次报SetIsBorderRequired不支持，改用已定位窗口置前+桌面边界裁剪。
- 首次zoom定位过程中，首屏额外render需245ms且未改善162ms长帧，已撤回，不延迟就绪掩盖。移除mpv GUI heartbeat在观察值未到时的同步get_property后，220428带探针首zoom32.97ms；继续无探针源码/冻结复测。
- 214318扩大缓冲仍FAIL：窗口辅助功能/置前产生585→2299ms同进程回调阻塞，不能靠不断增大缓冲结案。已按ADR-0014把现有单sink搬到独立进程，命名管道传控制/合并观察，生产缓冲回80ms；215022真实10s初测通过、callback最大13.95ms。58项定向回归通过，继续真实长测/冻结。
- 213151：18组V1/V2/both×1/2/4×0/seek全部通过，首秒PCM hash唯一、完整时长；G30次原生截图/窗口代际和cancel/apply通过，暂停偏移0ms。连续GUI p95为15.35/15.04/14.49ms；首次zoom171.61ms、4×窗口最大110.99ms未达门。冷1132.2ms，热仅代表驻留工程重入0ms。
- 212215真实FLV 300.10s/4×：单sink/单代际，但PCM仅298.31s，末端源时差7255ms，判FAIL并保留321.3s真实loopback。ring有料但回调最长290ms，而native buffer仅60ms，空读计数不能代表设备无断续。
- 212920将native buffer改320ms：30.01s输出30.334s（含排队），时差不再增长；实测submitted2.414s/processed2.094s/native队列0.320s证明旧估计重复扣队列，已修正。仍须300s复测；增益试听最多受native队列长度影响。
- 音频所有权/格式/共享图/登录追加回归56通过；Web211412原生ACK p95 1×36.10/2×32.73ms达到40ms，30操作max303ms仍保留。
- 桌面截图发现当前审计窗口被其他应用遮挡，不能把这些桌面图计为用户可见G验收；原生mpv像素有效。需补窗口捕获；WASAPI整设备录音含其他应用声音，不能冒充纯本应用听感。
- 首次zoom cProfile绘制约29ms、总采样仍194ms；GIL采样发现临时parentless控件反复挂载完整QSS，改在真实Show前定根主题，正在复测，未先宣称根因完全关闭。
- 44项核心音频/代际/时钟/Web测试通过。p68广集17通过5失败（旧AI视觉/分析源码断言等，尚未隔离归因），不作为本轮全绿证据。新增实际成片音频矩阵待运行。
- Web205724：修正暂停预热每2帧采样被永久继承后，1/2×原生p95降至36.58/43.91ms；2×仍未达。Win32实验发现Python3.10 sleep(1ms)中位15.22ms，timeBeginPeriod(1)后1.06ms；正在验证有配对释放的actor生命周期请求。
- 真实FLV短测205947：8.10s连续4×、单代际/单endpoint/无ring starvation，实际loopback28.5s已录，但有capture discontinuity警告，首段相关性不足不能称听感通过。热切速首次发现长期漂移，新增共同锚点预缓冲。
- 300秒210225失败：仅约9.45秒PCM/10.3秒loopback，后续seek超时退出，未生成最终JSON，原日志/PCM/录音/线程栈保留。存盘序列已1260000ms（“六秒边界”初步猜测已被否定）。下一次加入连续阶段checkpoint、sink状态和loopback退出详情，先以V1/30秒+1ms计时精度分离变量。
- 20260908-204511 source reliability：1/2/4× PCM 精确1152000/576000/288000字节、每段一个generation、V2 PTS单调、G30次WinId稳定、暂停0ms；1× GUI p95 16.79ms略超门，不能称全部性能通过。此前203026/203940的PCM短缺样本保留：QIODevice内部预读绕过暂停/代际，自有ring改Unbuffered+发布门后不再短缺。
- 就绪门来自后台工程读取、分段GUI装载和播放器/音频/字幕/首paint实际信号；冷启动2258ms，但装载最大GUI间隔942ms尚需改善，不能用遮罩遮掩。热重进、错误、重试将补场景。主页专属缓存不抢占Studio装载。
- Web本轮204739基线：原生1/2× p95 57.66/77.11ms；write最大243.26ms、ACK p95 27.91ms；开始复用映射文件并补CDP队列指标，动画保持不变。
- 用户授权H盘录播目录；只读ffprobe已确认2026-09-06录播FLV/H264 2560×1440、AAC48k立体声，时长10160.334s，所有验收产物写tmp。
- P0-A 首批：官方新控制台使用Win32显示值1+CREATE_NEW_CONSOLE；仅spawn成功后提示，PID/退出/脱敏stderr入诊断；共享broker防重入、取消后官方status复查已有会话；AGY隐藏流禁止可见回退，保留stderr。21项登录控制流测试通过，实际OAuth未执行。
- 用户确认保留当前ffmpeg V2 worker，不切回Qt。第一次headed受限进程Shiboken DLL拒绝访问，已改正常Windows权限运行同一隔离tmp审计，失败日志保留。
- 已读取任务、源码基线、当前状态、active计划索引、上一轮plan/报告与相关架构/验证/ADR。

## Blockers
新OAuth与实际扬声器听感属于人工gate；不以此替代可自动完成的工程工作。
