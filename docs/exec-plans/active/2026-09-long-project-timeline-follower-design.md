# 真实长工程时间轴、follower 与 AI 设计闭环

## 强制收口快照（2026-09-09 17:00 CST）

用户16:53下达20分钟硬截止，最高优先级改为保存成果并结束；停止性能优化、长测、模型请求、视觉重试与新构建。以下历史Progress中的继续构建/复验计划已取消本轮执行。下一轮只做A，之后B、C各自独立。

分类与最新数字见[简洁交接](../../reports/archive/2026-09-09-long-project-closeout.md)。已实现有证据：时间轴/真实PTS/有界ACK/原稿与草稿状态/真实导出路径；已实现未验证：4d497a9 AI审计修正未做headed或冻结重验；诊断：V3 253.320ms冷提升重叠及原稿自身动作差异；未开始：r9/审美副本/最终MP4全帧；失败：r8 V3五分钟最大间隔、Web暖200ms、AI首次ACK审计、无索引冷首帧与PCM直接窗口2例。

收口前HEAD4d497a92472674b2891c6fe0d3f94b155be29907；运行6b22b27；r8完成且一次启动正常exit0，SHA见交接。唯一最小检查10.36秒，Python/Node语法及审计导入、15项定向测试通过。无未提交生产代码，文档/证据以收口提交保存；dist-prev既有备份保持未跟踪。不再构建r9、不重跑失败门。验收清单保持未完成，计划不移入completed。


## Goal
按 2026-09-09 用户完整交接要求，诊断并实现长工程 pan/scrub、V2/V3 高倍速、固定 AI 原稿解析/渲染/应用/导出和 Design Compiler；真实 headed 与独立冻结包分别验收，保留所有失败样本。

## Non-goals
不改独立音频端点/共享音频图、CLI 登录/凭据、识别或工程/settings schema、已有字幕编辑事务/阴影。不覆盖旧 EXE/主题，不 reset/clean，不修改用户工程/配置/录播。测试数据和缓存仅 tmp。

## Acceptance criteria
- [ ] A：真实 10160.334 秒 FLV 与真实字幕数量；分别 60 次跨十分钟 pan/scrub、滚轮/Shift 滚轮、放大后拖动、松手立即播放。pan GUI p95≤16.7ms/max目标≤50ms；暖/冷目标帧≤300/800ms；无旧 seek 积压。
- [ ] B：V1/V2/V3 单独及组合，1/2/3/4×，0/长GOP/中段、seek/热切速/显隐/clip边界、至少五分钟高倍速。首帧冷≤800ms/暖≤250ms，顶层30fps级/p95≤50ms，无>250ms未解释停帧或累积lag；逐帧PTS/映射/epoch/队列/资源证据。
- [ ] C：用户固定原稿逐层hash/class/keyframes/DOM/computed style/六帧实证；解释顶部黑条、静态、渲染悬挂及旧导出横幅五个原因；恢复三个用户触发的AI回归。
- [ ] D：不可变request、取消/超时/分类错误、当前主题渲染后才能应用/保存/导出、预览字节一致、原子导出+重读+隔离渲染；失败保留有效主题。
- [ ] E：结构化brief→三轻量方向→最佳完整主题→代码门→六帧/三秒动画→有界定向修复→可理解UI。保持当前provider/model/等级，未用视觉模型明确标注。
- [ ] 死亡搁浅固定主题：底部工业货箱/机械臂/舞台雨索/70-25-5色彩/入退场，短长中文/说话人/100/300/500ms cue；预览/应用/导出一致；暖首变化≤200ms、30fps级/p95≤40ms。
- [ ] 相关回归、七逻辑提交、独立新EXE及Build Truth、SHA256、状态/架构/报告/失败索引。未达门不得结案为完成。

## Current state
当前为上述强制收口快照；下面入口状态仅作基线记录。

入口HEAD=5aad3d1（运行源码ad3dc5c），tracked clean；仅dist-prev-8f242df-prebuild/既有未跟踪。r3 EXE 9533249字节，SHA256=6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3。H盘授权FLV存在，12401571998字节。.venv-main存在。

## Tasks
1. 基线、固定附件定位、真实长工程与分段追踪。
2. 时间轴可见区/LOD与latest-wins scrub；测量、提交。
3. follower PTS/首帧，再高倍速有界解码/停顿；分别提交。
4. AI原稿逐层身份/解析/应用，状态机/原子导出；分别提交。
5. Design Compiler与实际动态质量门、草稿交互；提交。
6. 真实长测、回归、独立冻结EXE复测、文档/报告/交付。

## Verification strategy
性能场景串行，QApplication headed/实际鼠标事件/原生mpv截图/实际ffmpeg/Chromium页面；offscreen仅作语义回归。源码和frozen分别记原始分布与失败，不用最终帧或短合成掩盖。所有tmp工程设置重定向，源媒体只读。CPU/GPU、PTS及上传和显示器扫描口径分开。用户主观确认单列。

## Findings
当前代码已有cue区间索引和磁盘波形LOD，不能仅因旧计划写P1就认定缺失；应测实际调用链。完整任务文本已读。请求原始AI输出/两张UUID截图/remaining-gates(1)在附件区、桌面/下载未找到（仓库有无(1)计划和startup-audio-login计划/报告）。已询问文件位置；不影响独立时间轴/解码工作。

## Decisions
视觉评审遵循PROJECT_STATE用户明确偏好，由Codex自身进行；不额外调用agy/付费provider。暂无证据前不预判V3四秒必为PTS偏移。

## Progress
- 2026-09-09：基线核对、保护边界与验证矩阵建立；开始现有链路审计。
- 时间轴里程碑：真实全长 FLV + 1225 条已有真实字幕语料，60 pan /60 scrub /60 wheel /60 Shift-wheel /60 zoom-pan。字幕语料来自另一场录播，不能冒充本 FLV 的识别结果，provenance 已记录。基线 `tmp/long-project/20260909-101535`，py-spy `tmp/long-project-baseline-profile.json` 证实 GUI 同步 freeze/JSON 和每点 exact seek；当前 `tmp/long-project/20260909-102914`，pan GUI p95 16.25/max 27.23ms（基线23.24/35.25）；scrub paint p95 0.994ms，GUI p95 33.94/max62.35（基线1484.83/2447.34），seek 929→122。相关既有15回归通过。松手目标帧暖/冷分布与真正立即播放仍需补测，106.66ms恢复测试发生在zoom-pan后，不能替代该门。
- 实现：latest-wins单粗seek/释放exact；拖动保留静态底图；窄cue省去不可读文字布局；波形LOD mmap/tile复用；用户向后seek不触发异常loop freeze，异常trace异步；预热仅附近8cue、单个快照分批，播放/拖动让路。
- follower基线 `tmp/long-project/20260909-102400`：三轨4× 两个follower均只1帧，3×有0fps；现有半帧晚帧丢弃可饥饿，PTS按requested+index伪造且热速率改变重启进程。真实FLV视频stream start_time17ms，无证据支持固定4000ms偏移。
- 用户已直接补齐27797字符原始主题，固定夹具 `tests/fixtures/death_stranding_original.txt`；解析/CSS校验通过。已定位默认inset与作者bottom布局冲突、SVG gradient id消失、LIVE裁掉舞台上部、生成失败fallback可覆盖及请求/导出状态缺少身份门，待实现/像素验证。
- PTS/常驻进程里程碑：`tmp/follower-native-pts-a.json` 双worker真FLV0/611234/3661234ms、1→2→3→4热切速均不重启（starts=1，seeks仅3次）。实际帧raw PTS17ms减container origin17ms=source0ms；第一原始帧/dts/timebase/请求与accepted记录完整。真实headed矩阵 `tmp/long-project/20260909-103751`：三轨4× V2/V3 36.0/35.4fps，p95 41.9/44.2ms，max180.4/183.7ms；所有组合p95<50ms。4个原有管道回归通过；80ms请求断言纠正为真实67ms帧，损坏媒体不再无限重启。冷1h原FLVseek1.1s失败保留；native upload ack、5分钟与frozen尚未验收。

## Blockers

- 模型修复授权已由用户明确补齐；本地proof证明完整trace不外发、theme/hash/例句/要求/目的地与批准载荷一致后审批放行。`tmp/compiler-current/20260909-124127` 实际唯一一次CLI请求28.063秒，内部工具权限提示后empty_response，原主题保留；未扩大CLI权限/未追加请求。脚本network_requests_this_run=0是在成功返回后才递增的旧计数，不能据此说“零次尝试”；实际1次尝试/0正文，原日志不改写。候选审美修复仍未通过。

- r2冻结 `124305`/`124509` 初始boundary-target失败，解码heartbeat超时重启；源码和512宽单独frozen probe均正常。只读py-spy `tmp/profile-frozen-start` 证实真正阻塞在display_bgra对有padding的plane调用to_ndarray后导入NumPy二进制模块（首次几个GUI viewport宽度触发，后续宽度恰好无padding因此恢复）。已以memoryview逐行pack替代，并用Pillow完成旋转/镜像避免该子进程首次引入NumPy。9种真实编码几何+4管道共13项通过 `tmp/frozen-stride-tests.log`；须新r3冻结完整复验，不择优覆盖r2失败。

- 首次独立r1构建在源码复核发现按钮入口遗漏后主动停止（无交付EXE）；补齐AI应用部分失败、样式范围正常应用的草稿身份保护，工坊READY不再误称已应用。真实按钮源码 `tmp/long-project/20260909-123556` 33/33通过；增加scope实际调用计数，由新独立r2冻结包再次验收。失败注入首次对slots实例改方法失败 `123501` 原样保留，已改为类方法临时注入并finally恢复。

## 2026-09-09 后续里程碑
- follower 上传/高倍速：全线程 py-spy `tmp/long-project-publish-profile-r2.json` 确认隐藏模型页全 tmp 扫描717/4108活跃样本、管道二次像素复制390样本、actor重复Path.resolve75样本。推迟隐藏页清理、按viewport×DPR×transform输出1.25倍采样（不改V1/导出）、只读memoryview免二次复制、原生ACK完整完成/取消契约。
- 最初五分钟 `tmp/long-project/20260909-104639`：按每轨(generation,epoch,PTS)去重后实际ACK仅33.37/33.68fps，p95 61.84/62.75ms，最大264.83/270.42ms，失败保留。不能用总ACK53.72fps冒充独立帧。
- 修补后完整五分钟 `tmp/long-project/20260909-111605`：V2/V3解码37.94/37.95fps；去重原生ACK37.50/37.54fps，p95 45.91/47.01ms，max120.98/233.33ms，GUI p95 14.89ms/max107.39ms，lag中位64ms、p95 82/81ms。25项管道/actor回归通过。native ACK代表mpv接收，不声称显示器扫描；截图阶段单独统计。源码随机GOP/边界/seek和冻结矩阵仍待补齐。
- 固定原稿逐帧 `tmp/death-stranding-frames/20260909-105646`：共享异步动画驱动后LIVE/Remotion中帧构图一致（已读图）。原稿保持不变，恢复SVG ids，去掉根层默认inset/额外flex包装；短cue使用共享动画时序拟合。真实隔离档案 `tmp/draft-gate/20260909-110513` 六帧与实际staging HTML导出重读通过；完整UI/成片/冻结仍待验收。
无附件阻塞：用户明确两张UUID截图不重要。真实同录播字幕工程未找到，当前性能语料来源明确且不修改用户工程。
- 完整60格 `tmp/long-project/20260909-114917` 的25个target失败为V1测量问题：24个误将SMPTE分号drop-frame标签按普通帧号解读，另一次零点引用启动旧代际。按正确标签重算V1真实frame-info在目标±17ms内，不能把误算的中点5秒偏移当产品PTS缺陷。采样去除截图后的ACK三轨4×≥37.34fps/p95≤46.92/max88.03ms；队列16/1/2，opens=starts=1、decoder failure=0。源码修正后边界/热速率/显隐 `120541` 4/4；V3恢复130.31ms。
- 新立即播放测量 `120745`：鼠标松手后9.67ms点击播放，首进展682.68ms；拖动前播放自动恢复659.22ms。此样本仍有约0.66秒恢复等待，不能写成≤250ms；已无原来约2秒。pan GUI p95/max13.78/26.08ms；scrub34.37/96.66ms，60轮120seek。其他滚轮/Shift/放大pan分别14.85/14.75/10.85ms p95。
- Compiler真实当前用户选择 `google_antigravity/gemini-3.8-flash-high`：`tmp/compiler-current/20260909-115825` 三方向+完整主题+一次定向修复，共204.6秒；两次被旧plate检查误拒。根因泛化bar子串将2px状态仪表柱判为平涂底板，实际cargo-plate有多层渐变。限定检查字幕占位符祖先后，原保存响应在 `120514` 无额外模型调用完成真实六帧/原子档案重读。当前AGY图片传输不支持，明确未视觉模型复核；自身读图仍发现大金色脉冲偏重，不把规则通过冒充审美通过。
- 编译器/主题身份/provider/真实音频图40项回归通过 `tmp/final-targeted-b.log`；九种旋转/镜像/SAR真实编码像素与FFmpeg相符，另4项实际解码管道通过。当前持续MOV90帧检测仅frame0失败（其余89帧符合），正在补初始CSS暂停，保留旧MOV与全90帧失败证据。
- 原稿实际UI `tmp/long-project/20260909-113956`：19项通过，含六帧、连续草稿、六个原生mpv的Web归属、原子导出/重读/重导入、旧回调/取消/忽略隔离。图像已亲自复核，下方货箱、金晶簇与舞台均存在。前两次无帧以及113405的普通镜像失败截图保留：导航后screencast状态未清、后台标签页暂停ready不能结算、多个LIVE标签争抢compositor可见性；每消费者独立headless window共享browser解决。草稿60.51fps/p95 28.05ms，初次368ms仍超200ms，不能将稳定帧率冒充暖首变化通过。
- 状态机最终源码 `tmp/long-project/20260909-121131` 31/31：增加每个native帧的当前worker/content key/cue time/实际ACK门，暖六时刻110.88–149.19ms；草稿60.60fps/p95 27.70ms，冷页首帧426.75ms另报。导出失败清除旧横幅、重试恢复、部分应用失败恢复冻结pending、取消/忽略/重导入通过。工坊按自有request取消、纯导出不改工程，Studio关闭作废controller并停止动画。
- 源码新增长中文/无speaker/100/300/500ms真实质量门后 `121746` 31/31仍通过。`tmp/death-stranding-frames/20260909-121234` 实际ProRes4444 113604643字节；全部90帧对LIVE可见MAE最大0.217702/255，首帧竞态由初始CSS强制paused关闭。TypeScript noEmit通过；p68为20通过/2失败，用户三项AI契约全通过，剩余transform鼠标字段与analysis源码文字检查不宣称绿。
- 发现并关闭预热路径错误：`120541`原检查4/4却漏掉边界约1437ms空层；prewarm用raw FLV、活动层用indexed，导致同一进程opens2。两入口路径/seek token统一、首次绑定允许已完成index后，`122545`新增边界250ms门，5/5，首原生右clip121.88ms。只统计实际active layers的ACK，避免把未呈现的预热帧误计。
- 索引进程冷/暖 `tmp/follower-cold-warm-indexed.json`：0ms163.84/30.67ms，611234ms296.70/124.26ms，5080167ms305.94/168.79ms；OS文件缓存未清。松手视频目标帧111/155ms，0.66秒首进展主要等待既有audio readiness，按边界不改音频。
- 正规run_tests编译通过，pytest到6%后90秒结束，自有进程树已回收；两个已有accuracy失败仍在。PYTEST_ADDOPTS反斜杠被shlex剥除形成误命名根目录，已核对路径并原样移入tmp保留，脚本改正斜杠；发布卫生复查仍为3个旧备份/旧脚本问题。没有修改这些受保护旧内容。
- 自动审批拒绝发送已生成主题到当前AGY模型作一次具体定向修复，理由为该具体payload/destination未获明确授权；请求未执行。当前已保存候选的大金环偏重与长中文nowrap为真实缺陷，规则通过不等于审美通过；固定用户原稿正常验证不受此阻塞影响。

- r3冻结：125325边界5/5、125344原稿真实UI33/33、125410时间轴通过；125508完整60格目标帧全部通过但三轨连续p95超50ms且退出c0000409。13:00:48日志只到audio_begin，两个audit在window.close()后直接quit绕过既有异步关闭；修为等待close_ready并记录audio_idle。130310五分钟ACK36.03/35.85fps，p9548.00/52.87ms、max383/398ms，失败原样保留。
- 冻结主进程采样tmp/frozen-long-r3/main-profile.json：主线程903样本，stable_hash重复深拷贝43样本、audit每秒递归process.children31样本。将进程枚举完全移到既有采集线程，同一tick快照hash只计算一次。225秒长帧与画布resize同步，未认定全是采样扰动；后续无附加采样复验。矩阵起播前暂停等待最长3.418秒，目标视频265.75ms已到，另录start阶段完整数据，连续播放5秒/五分钟从Clock实际前进起计，加入真实cadence门，不能用原来的target-only检查宣称性能通过。音频路径不修改。

- 后续131056真实三轨4×30秒：去重ACK36.75/36.78fps、p9543.66/47.71ms、max135.68/141.95ms，close_cleanup_completed/audio_idle均真且exit0。131329增加同轮follower到帧2ms有界合并后ACK36.34/36.41fps、p9545.82/45.33ms，原生发布由约63→50.86fps（去除重复上传，未降低独立帧目标）；最多202.78ms。48项快照/撤销/多轨语义、9项多轨映射回归通过。r4最终全矩阵及300秒复验须独立记录。

- r4 Build Truth全部一致：7a1265e，456输入，11825387字节，EXE SHA0377efa08a460911c0e8905ad44edb158d1f7608bf0603efcc9ae496ef17f722。真实原稿131859为35/35，草稿60.44fps/p9527.73ms，暖native126–163ms；但草稿fps不等于连续native。复核补缺口：使用现有web-clock audit+真实长FLV/原稿工程测连续native；新增可选真实导出workspace按钮在EXE内执行并保留缓存MOV/实际props；短cue增加15%/95%截图补齐中点。新r5须构建并复验，r4数据保留。

- 用户明确授权音频预览局部例外（原补丁tmp/audio-preview-index-proposal.patch）：仅预览层副本复用当前工程视频已启用的无损索引，不新建索引，不改endpoint/graph/时间戳/导出。生产解码命令12格PCM：0/249/250/611234/5080167ms×1/4共10格逐样本完全相同；尾部1×有8个立体声采样帧起点差0.166667ms，4×atempo输出不相同，正补共同AAC包及连续解码参考，不放宽原失败。
- r4完整132024：三轨12格全部37–38fps/p95≤43.75ms/max≤140.48ms；仅V1深seek起播超10秒(raw音频0PCM)及V2深seek2×一次ACK362.2ms未过。后者真实native RGBA文件write336.178ms：视频发布改为有ACK寿命的mmap双缓冲，跨epoch仍不覆盖未确认槽，detach停止发布线程。新增真实文件读取/取消ACK/释放mapping测试通过。r4后续五分钟在用户切换回合时被中断于167.8秒，不能称完成。
- 实际导出按钮首次133259失败：生产默认8个Remotion页面、原始1440p60fps/180帧，animation pause timeout。Web主题单段与分段总页面并发均限制2，不删ready门/不改画质；133857默认源规格34.454秒成功，缓存737571489字节，但验收自行重算props漏了prepared job的60fps导致缓存查找失败。改为只读观察真实advanced_overlay_command对应props；134657全部37门通过、实际720p30fps/90帧MP4与透明MOV保存。进一步发现正式compile_composition_data遗漏speaker，已补传snapshot.speaker；此项需要新冻结成片六帧对照，不能沿用手写CLI带speaker的证明。
- p68剩余两项已按当前真实契约修正：鼠标位置写cue.transform/一条撤销、共享style不动；分析模式用禁调用runner验证MODEL_SKIPPED而非查return文本。与原生buffer及advanced共27项通过。原20/2失败日志仍保留。
- 用户报告tmp占200GB，已核对并删除14份冗余11.54GiB索引/partial，共161.54GiB；保留103751共用索引。tmp33.38GiB、C盘空闲213.16GiB，JSON/日志/截图/主要MOV/旧包/用户源均保留；清理清单在reports/archive/assets/2026-09-long-project/cleanup-seek-index.json。后续验收的TEMP/TMP也归属自己的tmp输出，避免OS临时缓存散落。

- 源码135712深seek专项20格/63门通过，start10.11–79.83ms，三轨1/2/3/4×每路37.7–38.6fps、p95≤38.43ms/max≤130.82ms。已核对运行audio source真正采用唯一保留index，而canonical/导出仍原FLV。尾部AAC包/连续参考仍在核对，新的完整冻结五分钟尚未跑。

- r5 web-clock141421首次初始化错误：原稿预置时监听装晚，暂停同内容不会重复发帧。source142425 helper无main guard触发multiprocessing重入，142852又误将actor整数overlay ID当JSON字符串，失败原样保留。audit现显式新消费者，普通首帧与快速通道分别核对当前worker/content/cue时间/ACK，正常异步关闭并记录startup gate。
- 同时发现真实导入首帧就绪bug：首帧正常绑定canvas后没有填快速通道的_last_decoded，就绪门永等第二帧、30秒超时。以首帧实际QImage填相同解码结果后，143452导入就绪1633.494ms（此前30s失败），非伪造ready。连续native旧1.7秒两倍率曾p9541.67/41.52ms超40；全舞台占满对角时精确bbox短路+免整幅copy，LIVE整个构图限制960×540等量像素预算，原生文本自身已读图清晰、舞台完整，导出分辨率不变。144331源码14门通过：1×43.46fps/p9538.23ms/max40.98ms；2×45.33fps/p9535.11ms/max41.76ms。暖首32.01/132.89ms，新消费者首378.01ms另报，不冒充暖路径。
- 导出speaker使用与LIVE一致的显示名称而非内部id，36项Web/真实鼠标事务/Advanced回归通过；即将构建r6，仍须完整冻结验收与实际props全180帧，不据源码一次通过结案。
- r6冻结145234功能/正常关闭通过，但1×/2×原生p95=43.58/46.77ms失败，未作为最终性能结案。每倍率窗口扩至5秒并保存完整阶段native/worker记录；150902仍失败，旧1.7秒和5秒失败均保留。
- 151032主进程py-spy1881样本中，MainThread1335、播放阶段962，HTML sanitizer占385/962。安全清理对同一有界字符串+section缓存128项，变化字节仍重验、不缓存mutable DTO/异常；SVG标签/属性映射预计算。Web时钟改读唯一PlaybackClock当前presentation值，保留seek代际防护；mkdir仅在mmap槽分配时执行，细分锁/分配/写入计时。
- 151604源码1×56.95fps/p9526.03ms，2×49.70/p9530.44ms；但原稿cue约5.14→5.65秒CDP回调重复出现约250ms空档，主GUI/Clock继续、native处理仅8ms。152209以100ms无推帧后从同一运动页面捕获真实新图（不暂停/改钟/缓存冒充）后14门通过，2×48.53fps/p9529.27/max207.79ms。捕图追加page/generation/control与时间下界守卫，取帧await期间同cue seek代际变更必须丢旧图。
- 当前43项时钟/原稿安全缓存/同cue seek帧身份/波形/调度/缓冲定向回归通过；旧round24录制条带测试5失败另保留，不把已取消的整cue录制当当前实现。时间轴新增静态内容/局部重绘分离的clip计数、LOD/顶点、真实envelope访问及tile累计统计；指针替换/松手丢弃待发请求与decoder取消明确区分。准备r7独立构建，全冻结矩阵/300秒/实际1440p60成片仍待完成。
- r7正式冻结：831419a，EXE11831160字节，SHA4427862bd17ba6218e82fa92cd274d57a779a5a5838cef52d288eea51f85f000，SourceSHA9db72f18da16743cb49dc134801d00088eae55a0227c4561b4836bec02ab3e77，Build Truth456/444raw/233compiled一致。153744边界5门、153803实际原稿37门、153927时间轴、154055完整矩阵183门、154639连续300.016秒及155158音频/实际成片回归全部exit0；各项细表见报告assets/frozen-r7-metrics.json。
- r7连续Web153656的两个5秒窗口满足40ms门，但30次操作原先只记录函数调用，没有匹配native ACK；操作0缩cue清层、再回同cue没有重建会话，实际30次未发布。此发现不能用14个旧checks掩盖，原记录保留并列为验收缺口。
- r8修补：首帧身份包含worker/content/configuration/PlaybackClock seek generation；返回/Qt队列双门拒旧图，同cue重新进入可重绑。首次normal overlay也保存不可变context的实际on_applied ACK，30操作改逐一核验。Web mmap即使epoch变化仍等ACK再复用。page-scoped live_cancel只在await边界中止旧暂停截图，不影响其他页面/导出；已提交的CDP capture不能强行中断。暂停同代际微小观察校正不重复截图。
- 直接捕图移除重复透明背景emulation及额外RAF等待，以共享WAAPI就绪/冻结后实际captureScreenshot作为像素来源；r7真实按钮导出的2560x1440/60fps MOV对新版LIVE全部180帧通过，最大可见MAE0.169055/255。161714的GUI cProfile111228调用/83ms定位定时器重复注册与重复setGeometry；复用单一代际trace timer并跳过相同几何。42项最终定向契约通过。
- 严格30操作门目前仍未全部达到200ms：155519、155944、160349、160711、161252、162049等原始失败保留；最新源码全部30次匹配native目标帧，但换字并立即seek仍有208–292ms。未将这些失败调阈值/删除，也未据短窗口最好样本称全部性能完成。下一独立r8将完整复验并交付，明确列出未达项；非无限重复直到碰巧通过。
- r8冻结163437 Web15/16：连续帧间隔和30个当前目标ACK通过，200ms暖操作硬门仍失败。163506边界通过、163546时间轴通过；原稿163525在首次ACK检查提前失败，原因是旧theme-draft audit仍只读fast队列，遗漏6b22b27新增的immutable initial ACK队列。仅PUBLISH日志不算ACK证据，补查询/身份/原始队列保存后需重跑该场景，不能把这次AI失败写为已通过。
- 后续构建只变更theme_draft_acceptance_audit的测量读取，生产播放/渲染/导出代码保持6b22b27。将核对两个冻结包的原始文件和归档code对象，仅允许该验收模块差异，再复跑实际原稿与按钮导出；已通过的长工程性能不因无关验收代码变动而反复跑到最好值。

- 强制收口：r8全部运行已结束，无需要终止的遗留任务。只做一次最小检查和EXE启动，保存46条失败原件索引；本轮交接结束，下一轮阶段A先处理scrub GUI长尾，不混入B/C。
