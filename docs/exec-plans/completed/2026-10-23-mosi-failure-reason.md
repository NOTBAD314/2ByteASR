# 用户回报：MOSS Pro 云端第 2 段卡 24 分钟后失败，重试 3 秒就报同样的错，看不出原因

日期：2026-10-23。源码完成，未打包。代码分支 `claude/mosi-failure-reason-20261023`（`107de7f3` 修正与测试、`c142179e` 真实窗口检查脚本；工作树 `tmp/mosi-failure-reason-20261023/source`，基于日常来源 `claude/home-widgets-redesign-20261023` `e793799e`）；对照用 `tmp/mosi-failure-reason-20261023/base`（同一提交，分离头）。

## Goal

1. 一位用户（0.8.3）用 MOSS Pro 云端识别 96 分钟英语实况：进度页停在「已返回批次 1/2 · 云端识别中」24 分钟没动，然后报「上次提交的云端识别任务已结束但没有成功」，下面是一大段识别结果 JSON；重试多次都 3 秒失败。
2. 失败时把 MOSI 返回的原因（没有原因也明说）、哪一段、任务编号放进报错、完成页、重试确认框和排查报告。
3. 等云端时显示当前第几段、这一段已等多久；等得明显比平常久时在进度卡上提示，并说明可以继续等或安全取消（任务编号已保存，不会重复上传计费）。
4. worker 失败的报错详情不再贴已经转交的进度事件（识别结果 JSON）。

## Non-goals

- 不改 MOSI 的提交、续查、重交规则（不自动重交，不改计费相关行为）。
- 不改百炼 / Qwen Cloud 等其他云端路线的等待显示（只有 MOSI 报等待时长）；界面写法通用，以后可接。
- 不改识别结果、工程、设置格式。
- 不查 MOSI 那边为什么失败（没有用户的任务记录）。

## Acceptance criteria

- MOSI 返回 FAILED（`error` 为对象、字符串、空对象三种）时，异常、worker 的机器可读错误行、完成页错误文字和排查报告证据行都写明段落、任务编号和原因（或「MOSI 没有说明原因」）；已保存的失败状态再次运行时同样写明。
- 重试确认框照常出现（`failure_from_text` 仍能读出 `resubmit`），确认后照常重交。
- PRIMARY_API worker 失败时，错误里的 `stdout` 不含 `[2BYTEASR_API] ` 事件行。
- 进度卡在 MOSI 排队 / 识别中显示「当前分段」与已等时长；超过阈值时显示提示行。真实窗口检查（模拟 MOSI 服务）。
- 新测试改前失败、改后通过；相关测试文件逐个运行，失败名单与基底相同。

全部达成（见 Progress）。

## Current state

- 改前：`mosi_asr.poll` 遇 FAILED 只把 `error`（仅对象）存进 `task.json` 的 `remote_error`，异常文字固定为「MOSI 任务执行失败。是否扣积分…」；worker 的 `[2BYTEASR_API_ERROR]` 行只有通用说明。`_run_isolated_asr_worker` 失败时把 `stdout` 最后 4500 字放进错误，其中全是已转交的 `cue_delta` 事件。进度卡只有「云端阶段 / 已返回批次 / 最近回应」。
- 改后（分支）：见 Decisions；架构说明在 `architecture/recognition.md`「MOSS Pro 失败原因与等待」。

## Tasks

1. [x] 记进 KNOWN_ISSUES。
2. [x] `mosi_asr`：`remote_reason` 解析 MOSI 失败原因（对象 / 字符串 / 空）；`failure_detail` 写段落、任务编号、原因；轮询与已存 FAILED / UNKNOWN 的异常带 `remote_detail`；进度回调第四个参数带 `remote_waited_seconds` 与 `request_audio_seconds`。
3. [x] `cloud_api_worker`：可重交说明后接 `remote_detail`；进度事件合并附加字段。
4. [x] `asr._run_isolated_asr_worker`：交给事件处理的 `[2BYTEASR_API] ` 行不再收进失败文字。
5. [x] `diagnosis_checks._marker_category` 改用 `failure_from_text`（JSON 解码，不再用到第一个 `} ` 就停的正则）。
6. [x] 进度卡：「当前分段」「本段已等 / 云端已等」、过久提示（`progress_model.cloud_wait` / `cloud_wait_limit`）；新文案九种语言（繁體中文暂用逐字转换）。
7. [x] 测试 + 真实窗口检查 + 相关测试对照。
8. [x] 文档：PROJECT_STATE、RECENT_CHANGES、KNOWN_ISSUES、`architecture/recognition.md`。

## Findings

- 本机 MOSS Pro 记录（`%LOCALAPPDATA%\2ByteASR\cache\asr-jobs`，只读）：16–24 分钟音频提交后 81–151 秒完成；从没有过两段的任务。
- MOSI 任务查询文档（2026-10-23 查）：失败时 `status: FAILED`，`error` 是「任务执行失败信息」，示例为空对象，没有列出原因码；没写处理时长、超时或保留期。
- 用户报告里错误约 4858 字，`stderr` 部分约 230 字，正好是「已保存远端终态 FAILED」那条加机器可读行；「用时 3s」也说明最后一次没有联网重交。

- 用户报告里第 2 段大约 37–40 分钟音频；真实窗口检查用 61.5 分钟合成语音，`plan_ranges` 在 51:05 切开，第 2 段约 10 分钟。

## Decisions

- 等待时长从任务的原始提交时间（`task.json` 的 `submitted_at`，墙钟）算，续查也接着算：用户关心的是 MOSI 那边拿着任务多久，不是这次运行了多久。
- 「明显超时」阈值 `max(10 分钟, 本段音频 × 0.3)`：本机实测 16–24 分钟音频 1.5–2.5 分钟完成，40 分钟一段 12 分钟才提示，留了数倍余量；只提示，不自动取消或重交。
- 额外信息走进度回调的第四个位置参数（不是关键字参数），现有回调（`lambda *a`、`lambda state, *_`）不用改。
- 不再把已转交的 `[2BYTEASR_API] ` 行收进失败文字，而不是事后过滤：这些行已经进运行记录，也省得整批识别结果占内存。
- 繁體中文：`tmp/nocuda-r3/opencc-venv` 已不在，按 `locales/README.md` 让新文案走逐字转换，等下次统一重新生成。

## Blockers

无。

## Progress

- 10-23：查清原因（见 KNOWN_ISSUES 同日条目），建分支与计划。
- 10-23：提交 `107de7f3`。新测试 10 项（`test_no_cuda_cloud_asr.py` 6、`test_api_progress_token_usage.py` 2、`test_run_diagnosis.py` 2），放到基底跑 9 项失败（排查证据那项改前也过，守住原因在证据前 220 字里），分支全过。`test_mosi_upload_is_not_bounded_by_the_connect_timeout` 在基底和分支都偶发失败（SSLWantWriteError 的报错文字），原有情况。
- 10-23：真实窗口 `scripts/verify_mosi_failure_headed.py`（提交 `c142179e`，`tmp/mosi-headed-r1`，私有桌面 1440×900、100%）24/24：第 2 段等待时「当前分段 2 / 2」「本段已等 00:06」、没有提示；安全取消后任务编号和 PROCESSING 状态保留；把提交时间往前拨 25 分钟再开始，没有上传，「本段已等 25:11」并出现提示与详情；假服务回 FAILED 后，存下的错误、完成页、排查原因（`cloud_asr_resubmit`，证据含原因）、重新提交确认框都写着「第 2 / 2 段（51:05–1:01:30）的 MOSI 任务（任务编号 seg-2）执行失败，MOSI 返回的原因：…」，错误里没有 `[2BYTEASR_API] `；确认框按取消，假服务只收过 2 次上传。截图看过：提示行与详情在卡片里完整显示，完成页文字栏窄、末尾截断是原有版面。
- 10-23：34 个相关测试文件与基底逐个对照（`tmp/mosi-failure-reason-20261023/tests-base` / `tests-branch`，`compare_tests.py`）：没有新增失败；`test_completion_recovery.py`、`test_run_reentry_guard.py` 两边都超过 7 分钟，原有情况。真实用户数据目录前后清单的变化都来自当时开着的日常程序（20:34 启动，用户自己的「未命名工程 46」和 Studio 预览图）；测试与真实窗口检查都在隔离目录里。借来的 `tools`、`assets/fonts` 链接已移除。
- 10-23 晚：第二份报告（`1023CERBERVT.mov`，同一位用户、同样 MOSS Pro 分两段、第 2 段 PROCESSING 后失败）。报告里「字幕时间轴：local」说明用户换的是时间轴模型；英语任务的时间轴本来就改走 Qwen3 对齐（`moss_firered_pipeline.py` 按任务语言改道），所以换 FireRedASR2 对这次失败和英语都没有作用。
- 10-23 晚：你同意后用你的 MOSI Key 做了一次真实调用（只读 `secrets.dat`，其余在 `tmp/mosi-failure-reason-20261023/real-mosi/run` 隔离目录；分支 worker、与程序同一路径）：Windows 语音合成的英语（Zira，40 句游戏实况口吻，61.5 分钟）切成 0–57:03.5 与 57:03.5–1:01:30 两段。**两段都成功**：第 1 段 MOSI 处理 304.7 秒、700 条；第 2 段 26.9 秒、53 条；共 753 条，全程 358 秒，约 ¥2.05（按 1.025 小时 × ¥2）。接缝前后句子完整，没有切断的词；进度事件里 `remote_waited_seconds`、`request_audio_seconds` 照预期上报。英语准确度：对照原稿 10,563 词，词错率 0.56%（替换 33、漏 11、多 15），替换几乎都是写法（five→5、frame rate→framerate），干净语音上 MOSS Pro 英语本身不弱。没覆盖到：用户第 2 段约 37–40 分钟（这次 4.4 分钟，但第 1 段 57 分钟也成功）、真实游戏声音（音乐、音效、叠话）、用户当时 MOSI 的服务状态。结论：分两段这条路本身没问题，用户那边第 2 段为什么失败仍要看 MOSI 给的原因（`task.json` 的 `remote_error`，或新版直接显示）。
- 10-23 晚：你要求和 Codex 的 Studio 候选一起打包换入日常。真实窗口检查改成程序内场景 `twobyteasr/acceptance/mosi_failure_audit.py`（`TWOBYTEASR_ACCEPTANCE_SCENARIO=mosi-failure`，提交 `632a2271`），这样能驱动打包程序和它自己的 `--asr-api-worker`；源码跑 22/22。合成分支 `claude/daily-mosi-studio-20261023` `c47394c2` = 19:45 日常来源 `e793799e` + Codex `660c58d6` + 本分支（两边文件不重叠，无冲突）。以 19:45 日常的暂存树为底打包（`tmp/daily-20261023-mosi-studio/candidate/build-r1`，EXE `5405e329…`）：与日常相比程序内 36 个模块改、4 个新增，全在两轮的改动里；47 个运行库与 `base_library.zip` 取自日常；构建核对 0 处不符。打包程序真实窗口：MOSS Pro 22/22（`cloud_worker_launch launcher=frozen_app`）、Studio 35/35、首页 46/46 / 34/34、AI 卡 64/64、完整编辑 25/25、新手教学 19/20（与日常同一项）。53 个相关测试文件（两轮合计）失败名单与 `e793799e` 相同。22:27 守着 `8654d0dd…` 换入，新旧两版逐文件核对、启动器与设置未变；换入后 `dist` 46/46、22/22、35/35，根目录启动器 22/22（打开新版）。第一次从根目录启动器跑时检查脚本同时设了 `HTTP_PROXY` 和 `http_proxy`，.NET 启动器因此起不来（停在私有桌面的错误框，已结束该测试进程）；脚本改为每个变量只设一种写法（`7d82e0dc`，合成分支 `7cf8e325`，不影响日常程序）。交付与回退：`releases/local-daily-20261023-mosi-studio`。
- 10-23 晚：你同意后用用户原音频 `10月20日.mp3`（5764.6 秒，与报告一致）走日常的云端代码跑真实 MOSS Pro（约 ¥3.2，`tmp/mosi-failure-reason-20261023/real-mosi-user/run`）：切点 3362.3 秒，与用户那次一致。两段都成功（1,048 + 648 条）。第 1 段 56.0 分钟 MOSI 238 秒；第 2 段 40.0 分钟 MOSI 863 秒，全程 PROCESSING（只有第一次查询是 PENDING）。第 2 段说话占比 42%（第 1 段 49%）、3,849 词（6,262）、48,600 token（71,955），内容并不更难。新版提示阈值 720 秒，这次会在第 12 分钟提示。结论：这一段在 MOSI 那边就是慢、偶尔超时失败，原因在 MOSI 内部。
- 10-23 深夜：你问是不是两段上传造成冲突。核对：两段先后提交（第 2 段在第 1 段 SUCCESS 那一刻 22:48:34 才建立），任务编号不同。对照实验（`real-mosi-user/controlled_mosi.py`，四个请求同时提交，约 ¥4.0）：A 第 2 段单独整段 40.0 分钟 864.1 秒；B 开头 40.0 分钟 198.2 秒；C1 18.6 分钟 97.7 秒；C2 21.5 分钟 167.8 秒。A 与之前程序流程的第 2 段（863.0 秒）几乎相同，文字 3,854 词（两半 3,852），覆盖到 2402.1 秒。第 2 段无人声部分更响（中位 −36.7 vs −42.2 dBFS）。MOSI 同时接受了 4 个任务，没有 429。公开资料（OpenMOSS/MOSS-Transcribe-Diarize issues #26、#57、#34、#17）：开源版长音频约 16K token 提前结束、截断与重复、英语提示词语言漂移，社区切 20–30 分钟。结论：不是我们分段造成；这段音频整段送 MOSI 走一条可重复的慢路，切到约 20 分钟就正常。可做的改进（未做，等你决定）：长素材切成约 20 分钟、几段同时提交；代价是说话人编号按段分开更碎。
