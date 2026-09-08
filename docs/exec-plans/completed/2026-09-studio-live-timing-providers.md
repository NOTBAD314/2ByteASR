# Studio 实时时间编辑、字幕前景、Web 动效与 CLI Provider

## Goal
完成用户 2026-09-08 附件全文请求：P0-A 时间轴移动/resize 临时事务；P0-B 画布拖动阴影；P0-C Web 播放时钟/性能/透明边界；P0-D Balatro 重做；P0-E Antigravity 统一诊断/High；P1 Codex CLI。交付可审查分块提交、新独立 EXE、源码及冻结运行证据与独立交接报告。

## Non-goals
不改识别、工程、settings 数据契约，不改用户工程/配置/输出，不覆盖旧构建。不更换 Qt/mpv、不另造播放器/字幕渲染链、不接 Fidelity 到实时播放。不以延长超时、吞错、减少动画掩盖问题。音频图、波形 LOD、全量恢复矩阵、五主题组件、发布门与 GPU 原型保持 backlog。

## Acceptance criteria
- [x] A：移动/两边 resize 在鼠标未松开时块/时间标签/吸附线与播头处显隐更新；多选、多轨、缩放/滚动、最小时长及重叠规则保持。取消恢复、release 一次命令/undo。临时阶段工程写入和正式 ASS/LIVE 编译 0；视觉 p95 ≤16.7ms，记录实际值。
- [x] B：单一前景 owner，cue/revision/generation 拒绝旧结果；正文/描边/阴影一致。明显偏移/模糊阴影 20 次拖动及 seek/play/undo/redo 连续原生像素证据。
- [ ] C：统一 PlaybackClock→cue local，single-flight/latest-wins，可取消；无串行逐动画 ready；生产无 demo replay，换 cue 无页面重载，短 cue 正确。冷/暖首变化 ≤1000/200ms，1×/2× p95 间隔 ≤40ms，30 次操作无 >250ms 异常停顿；未达到如实列瓶颈。
- [x] C 功能：9/9 源码与冻结；数值目标部分未达，上一项有意保留未勾选（KI-25）。
- [x] C：16:9/非16:9 真实 mpv、composition、Web 尺寸和 alpha/crop 逐层取证，不以裁视频遮黑条。
- [x] D：六个必需对象真实可辨、参与入场/持续/出场；长短中文可读；六时点预览/实际成片像素或感知对照，自身视觉评审。
- [x] E：两 UI 共用 adapter/session/model registry/选择；缓存先显、后台刷新/取消；七阶段耗时/退出码/脱敏摘要；High 保存重开及真实设计请求，失败保留原始原因。
- [ ] P1：实查本机 codex help/login/exec 能力；官方主动登录/取消/重检/退出，隔离只读设计请求，不读写凭证；能力真实、schema/安全管线、诊断复制，未安装/未登录/失败测试。人工 OAuth 独立 user gate。
- [x] P1 可自动验证部分：官方 CLI 已有会话、真实设计/图片/schema、UI/目录和错误分支完成；新 OAuth 交互仍未验证，上一项留作人工 gate。
- [x] 源码/冻结 headed 工作流验证与回归；11 组实现提交和收口提交；独立包文件数/构建时间/大小/SHA；更新状态/架构/本计划/归档报告。源码既有暂停收敛两次失败、一次带探针通过，明确记入 KI-26，不宣称所有回归稳定。

## Current state
本轮实现、证据和独立 EXE 已交付，计划按用户允许“指标未达如实报告”的口径归档。保留 KI-25 Web 数值门、KI-26 暂停收敛风险与唯一人工 OAuth gate，归档不表示这些问题已解决。最新结论以本节和下面 Final verification 为准；Progress 的旧“继续/未登录”文字是当时阶段记录。

入口 HEAD `b8c3cd5`（分支 feature/subtitle-studio），tracked clean；仅 `dist-prev-8f242df-prebuild/` 未跟踪。上一独立包 `dist/studio-polish-20260908/2ByteASR/2ByteASR.exe` 运行提交 f9c8ac3。用户引用 d572f94 是上一轮入口，不是本轮基线。附件 HTML 只读，修订以新档案交付。

## Final verification
- 正式入口编译门通过，pytest到6%后90秒终止自有进程树；独立accuracy_consensus为2失败4通过，与旧记录相同。发布卫生最终3个旧问题，新增MP4归档副本已移出受发布门约束的文档树，原预览视频仍在tmp。
- 新包 `dist/studio-live-20260908-r1/2ByteASR/2ByteASR.exe`，runtime `810dad7`，2026-09-08 19:16:29 CST，EXE 9432703字节；431源码输入，419原始文件+11编译模块+1spec已分类核对。EXE SHA256 `048507e9fd50af5872cc1e6ac6d7d2f7bfb00fa3cba7b4ff5ccb094d40f1a570`。
- 最终源码191404/冻结192201 A/B各102/102；120指针帧p95=4.721/3.884ms，工程写/正式ASS提交与完成/LIVE编译0，release1；20组动态阴影连续帧通过。
- 源码184843/冻结192556 C功能9/9；冷首1354/921ms，原生ACK p95=56.3/75.3及52.7/55.3ms；30操作最大224/258ms。暖首均<200ms；其余性能缺口见KI-25。
- D185822六时点实际MOV对LIVE MAE0.43–0.69/255、四边alpha0；冻结使用同一字节主题资产并验证16:9/4:3原生效果，自身视觉通过。
- 源码190721/冻结192707 provider各13/13；High保存重开并真实请求29.319/12.322s；Codex7.886s冻结schema设计与已有登录会话通过。单独图片7.345s、High完整网页95.875s、Luna完整网页223.75s（含修复）；Sol完整网页120s超时仍有失败记录。新OAuth交互未验证。
- 19文件147项定向断言通过；round14退出崩溃定位到测试缺失窗口清理，补齐后5passed/exit0。冻结feedback193530为22/22；源码193256/193700暂停检查失败，194230有效时钟探针22/22但54ms最终位置校正，保留KI-26。
- 独立报告 `docs/reports/archive/2026-09-studio-live-timing-providers.md`，before/after、六帧与紧凑原始数据归档于同目录assets。源码/冻结性能是本机短合成工程，非显示器呈现/长录播/声卡外录。

## Tasks
1. 建立源码/运行基线和探针，优先 A、B。
2. Web 时钟/帧路径复现与修复，透明来源分层定位。
3. Balatro 主题重制及预览/导出六帧验证。
4. Antigravity 状态/模型/诊断共源，真实 High 请求。
5. Codex CLI provider 与 UI，自测可验证部分。
6. 按文件回归、源码及 frozen headed、独立构建与交接。

## Verification strategy
使用 .venv-main，Qt 单测逐文件 offscreen；headed 使用隔离 APPDATA/LOCALAPPDATA/QSettings 和 tmp 合成工程。Qt grab 只评 UI，mpv 原生截图/连续帧评视频字幕；真实 QWebEngine/Chromium 记录时间/DOM/动画/合成。冻结通过既有 acceptance 守卫在实际 EXE 内运行。真实 CLI 请求仅发送测试设计内容，不发送用户工程。性能注明采样与设备界限，不把回调耗时当完整视觉延迟。

## Findings
- 附件 __2byteSeek 含每动画 60ms capped ready；末尾含 setInterval(replay,3400) 和点击 cloneNode。生产传播路径尚待验证。
- 上轮空间拖动不等于时间轴编辑；当前新反馈须重新复现，不能沿用上轮 PASS。
- 基线 headed `tmp/theme-track-playback/headed-/20260908-161525/`：时间轴 100px 应为 549ms，实为 483ms；直接修改工程 cue 已复现。该场景索引/工程 cue 为同一个对象，不能宣称副本不同导致本例冻结。局部 repaint/缓存索引与直接修改相混是进一步风险。
- 生产 `LiveWebPreviewWorker.configure` 显式 `auto_replay=False`；档案 demo 循环没有随 JSON 导入生产。LIVE 冷启动仍调用 `ensureWarm`（含 Remotion bundle），录制完整 cue 时持有全局页锁、录制时间又被拿作播放时间，待定量。

## Decisions
遵从 2026-09-08 用户偏好，视觉由 GPT/Codex 自身评审，不使用 agy 视觉评审。Antigravity provider 诊断仍属本轮范围。

## Progress
- 最终源码A/B `184543`100/100通过：三种手势×两视口、多轨、吸附/50ms/重叠、Esc、正常autosave worker落盘并恢复相同cue边界；实际工程磁盘写和正式LIVE编译在拖动期间均0。20次含明显偏移模糊Graph的拖动/播放/seek/undo/redo保持单前景与阴影。
- 最终源码C `184843`9项功能通过，含真实Web时间轴边界即时隐藏/取消恢复/保留原页面。冷首Web原生帧1354ms；1×/2×暖首发布80/160ms、发布p95=47.1/63.7ms、原生ACK间隔p95=56.3/75.3ms、30操作最大224ms。冷首帧与持续帧率仍未达目标，报告明示。
- D最终配方复跑`185822`：六时点实际透明ProRes MOV解码对LIVE可见像素MAE0.43–0.69/255，四周alpha0；100/300/500ms、长中文、横竖画幅静帧取证。没有删除六物件或降低动画。
- P1追加真实图片请求：官方本机模型协议中省略的inputModalities须按CLI自身生成schema的default解释；gpt-5.6-sol真实识别了筹码250、×4及中文牌体，7.345s/schema1.25ms。新联调`185248`暴露CLI空模型被通用API默认值回填为Qwen；修正endpoint空语义并禁止CLI读取API密钥，31项回归通过。该次High上游readiness超时保留失败记录，最终UI重测中。
- B 第二根因（真实175% DPI）：`LiveLayerCache.materialize`把物理bbox原点作为DPR画布的逻辑坐标再次放大，阴影被移出画布；tracking首次重绘又只恢复文字。`183517`同时采集分层PNG定位，修正后125/150/175/200%逐图层像素回归通过。`183916`20次原生动态交接95/95通过，阴影评分交接前后保留，不再只测收敛末帧。保留图层snapshot并将tracking文字/阴影同时更新。
- A 第二里程碑：提前预热现有LIVE快照/编译场景，手势帧复用准备结果；时间轴复用静态底图，仅重绘字幕轨与临时引导线。`181537`120指针帧输入→paint p95=6.75ms，正式LIVE编译0。补实际磁盘写计数、吸附/50ms/重叠与提交后自动保存恢复，最终源码/冻结复核继续。
- C 补充：真实mpv上传ACK确认后才复用原始图像文件，后台PNG解码与Qt镜像共享结果，透明终帧真实清像素；时钟差分使用高精度perf_counter，Web视口匹配物理视频区域，50–300ms cue不再强行扩到300ms。`183630`串行源码冷首张真实Web原生帧2228ms，暖首帧57/144ms，1×/2×间隔p95约51/50ms，仍未达冷1s与p95 40ms；保留诚实性能缺口，不能用之前错误的普通字幕首上传计时。
- P1 源码已验证：`20260908-180647` 真实 Home/Studio 11/11通过（High另一次设计意图schema13.61s）；官方 Codex 在普通用户权限能读取已有登录状态，工具受限进程的“未登录”不代表实际 EXE 用户态状态。`tmp/codex-real-design.json`通过现有登录以 gpt-5.6-sol 真实生成只读设计，8.84s、首字节0.496s、schema1.29ms，30项相关回归通过。未自动点击登录/退出，新EXE交互OAuth仍为人工gate。早一轮完整网页生成首稿因持续动画物件不足拒收，重试被审计总时限截断，证据`20260908-175736`保留，不计通过；完整High网页成功仍以独立95.875s证据为准。
- E 已提交 `0cb6e65`：两 UI 共享有效配置运行时与目录缓存，独立 models/readiness，真实首字节/取消/脱敏，七阶段诊断；39项服务商/主题回归通过。真实 `gemini-3.8-flash-high` 完整设计95.875s、source=ai且通过契约，证据`tmp/agy-high-design/result.json`，未降档。用户截图Home底部含未保存修改，不能据此断言所有差异都来自缓存。真实UI保存重开/frozen继续。
- P1 实作中：官方`codex-cli 0.147.0`路径为`Programs/OpenAI/Codex/bin/codex.exe`；PATH的`codex.cmd`是OmniaKey转发脚本，适配器优先官方二进制。官方login status当前未登录；官方app-server model/list实际返回5.6-sol/terra/luna、5.5、5.2，未臆造models命令。OAuth与登录后真实设计留唯一人工gate。隔离临时目录、stdin提示、read-only/ephemeral/ignore-user-config/ignore-rules、关闭shell及扩展工具；增加原生schema与jsonschema 4.26.0本地校验依赖。
- D：内置Balatro替换为Dealer Press，六物件、压铸/洗牌/收纳爪/短cue时长协调，舞台完全透明；新可导入档案`assets/themes/Balatro_Dealer_Press.2byte-theme/`，不覆盖用户档案。修正安全SVG属性大小写，viewBox不再丢失。17项主题/生成/工程回归通过。六时点`tmp/balatro-frames/20260908-170713`，LIVE与实际ProRes MOV解码帧可见像素MAE=0.43–0.68/255，边缘alpha=0，长句和100/300/500ms短cue已截帧；渲染器默认box-sizing差异已统一。源码30操作工作流通过，但此次与导出并行，性能数字不作为最终稳定性结论；结束前需串行复测最终配方与frozen。
- C里程碑：共享浏览器/独立页面租约、删除生产整段录制、single-flight最新时钟与带身份帧、同主题换时长DOM快路径、无demo与逐动画ready等待、统一预览/导出尺寸；24项Web回归通过。真实源码`20260908-165606`，1×/2×发布p95=45.0/56.7ms，首帧32.6/45.2ms，30操作最大266ms；性能尚未达标，须在牌体纹理改版后继续测量。mpv容器与theme_canvas均为[0,61,600,338]，外部61px留白来自600×460窗口适配16:9，不是效果层额外黑条。
- B：输入 raster 绑定身份与动画合成输出分离，geometry sync 不重绑旧帧；异步 LIVE 增加单调 generation，拖动终帧保留至正式视觉原子接管；Applied Graph 暂停也保持 LIVE。25 项相关单测通过；第二次源码 headed `20260908-163122` 54/54 通过（静态收敛样本），新增立即交接与播放连续采样，动态/冻结验收继续推进。
- C 基线：真实 Chromium `tmp/web-baseline/measurements.json`：LIVE set 内部 4574.6ms，其中 bundle 4255.0ms、browser 253.9ms；已加载 play 内部约35ms，30 次暂停 seek 104–129ms。原始页持续帧接近60fps，尚未复现单页十秒冻结；生产导入确实剔除档案 demo 循环。
- 基线导航、附件全文/三图/theme.html、上一轮计划与架构已核对，实施前建立本计划。
- A 第一里程碑：独立 `CueInterval` 临时状态、Qt 下一帧合并输入、内容区坐标、预览标签/引导线、multi-track 选择保留、50ms clamp、单次时间/轨道命令、Esc/hide 取消、autosave 延期。新增 3 测试通过，既有 timeline 工具 20 项通过。
- 源码 headed `tmp/theme-track-playback/headed-/20260908-162533/` 已运行六组移动/两端 resize、两缩放、临时时间穿越播头、Esc、多轨撤销及 20 次空间拖动/seek/play/undo/redo。阴影静态收敛后的 100 张原生帧没有变化；这不等于已复现/修复用户的动画阴影闪烁。冻结/动态 motion 连续验证待完成。

## Blockers
唯一需要用户操作的 gate 是新 EXE 内官方 Codex OAuth 登录/取消/重新检测/退出；不主动操作其真实账户。Web性能与暂停收敛为已记录技术缺口，后续优先处理，不用人工gate替代工程结论。
