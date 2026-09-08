# Studio 登录、首屏就绪、起播音频与增益修复

## Goal
落实本轮用户全文请求：Codex/AGY 登录、真实首屏就绪门、V2 起播、4× 音频和共享音频图、G 黑屏及拖拽、Web KI-25/26；分块提交并构建新的独立 EXE。

## Non-goals
不重做已通过的时间轴手势、阴影、Balatro；不改识别/工程/settings schema。保护旧 EXE、dist-prev-8f242df-prebuild、用户工程/配置/输出/CLI 凭据，不 logout/reset/clean。P1 波形 LOD、组件系统、完整恢复矩阵不展开。

## Acceptance criteria
- [ ] 登录启动修复：官方路径、可见 Codex 终端；AGY 无 shell/CMD；取消/失败不撤销已有会话；纯文本错误；重复点击隔离；源码/冻结。
- [ ] 真实阶段加载、可返回/重试、冷/热分开、首次 zoom/play 最大 GUI 间隔 ≤100ms，连续交互 p95 ≤16.7ms；静态 chrome。
- [ ] V2 generation/首秒视频 PTS 和 PCM 无重复回退；V2-only/V1+V2、seek/resume/cut/rapid、1/2/4×。
- [ ] 单一 endpoint 和音调语义、倍率原子切换；共享可序列化音频图含默认0dB/gain/mute/solo/linked trim/range/source ID，预览与真实导出一致。
- [ ] 4× 五分钟与至少20分钟真实FLV/AAC；设备loopback可用则录音，否则明确人工听感 gate。
- [ ] G 开关30次原生像素/WinId稳定；水平拖动/修饰键/键盘/0dB/取消/单次undo。
- [ ] Web 队列/阶段耗时可测，稳定30fps级别、p95≤40ms；暂停固定在请求时间不再heartbeat回跳；保留失败样本。
- [ ] 相关回归、源码和冻结 headed、独立EXE路径/大小/SHA256、文档/报告和逻辑分块commits。

## Current state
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
