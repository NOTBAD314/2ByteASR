# 临时空间、相邻字幕原子交接与局部 AI 修复

## Goal
按用户2026-09-12续接要求，先回收根tmp可重建大文件，再修复相邻cue空帧、CLI输入预算和AI最小修复事务；完成AI正常窗口闭环、长字幕与完整回归后才构建一次独立onedir，并验收冻结行为。

## Non-goals
不删除tmp外目录、源码/Git/虚拟环境/权重/用户原片工程/正式证据/dist；不跟随链接。不改默认启动器、不覆盖旧包或用户修改、不push。不将外部模型用作视觉审核员；不改安全门和用户数据schema。严格播放/真实PTS/旧HTML等价依既有门诊断，不能由其他通过项替代。

## Acceptance criteria
- [x] tmp绝对路径/reparse/占用/一二级目录与引用清单；先提炼三个指定请求及唯一失败证据，输出计划，再逐批删除；前后实际空间及精简manifest。
- [ ] 半开区间单一边界选择；A[0,1000)、B[1000,2000)的实际帧PTS/内容身份/像素证据；无全局epsilon，无先清空后异步渲染，无迟到覆盖。
- [ ] 24/30/60/59.94fps；0/1ms/100ms间隔、重叠、2/20/1000cue、单/双轨/speaker、播放/精确seek/拖动、三路预览及导出，源码和冻结分别记录。
- [ ] df50原始预算组成与前后数据；五操作预算/输出预留、官方CLI传输、局部截图/源码白名单与严格diff，正常窗口真实CLI验收。
- [ ] 聚合独立错误；有限数值/类型/单值patch、局部stage/URL/selector和冲突候选再生成；完整重验和代际取消receipt/费用。指定历史安全派生重放。
- [ ] 本轮最多新三轮正常生成；一组通过后停止，Astra直接15帧审核→选择→应用→保存→退出→新进程重开核对。
- [ ] 显式换行/长句安全软换行、180px宽度、碎笔画根因、p24b/round19及全仓其余测试/卫生逐项处理；不以旧基线失败结案。
- [ ] 无maxfail完整回归；源码门满足后只构建一次新包，Build Truth/完整目录/冻结专项，清理新work/cache。
- [ ] 每阶段提交、PROJECT_STATE/架构/证据更新，最终tmp复查；准确分层报告所有门。

## Current state
入口HEAD 62f66fc5f958ef476ea2ab5c168cbce2f1d80f56。用户已有docs/reports/archive/2026-09-12-cli-playhead-html/README.md修改及dist-prev-8f242df-prebuild未跟踪目录保持。续接本轮正式README为docs/reports/archive/2026-09-12-motion-selection/README.md；附件目录仅有本轮pasted-text，没有独立README(5).md，以上一轮正式交接对应内容为依据。

## Tasks
1. 只读盘点、请求取证、提炼、审核明确删除集合、逐批回收。
2. 最小边界基线、三路原子交接与紧凑逐帧证据。
3. CLI预算及聚合局部修复，安全重放/正常窗口真实调用。
4. 长句/换行/旧失败完整修复与源码回归。
5. 正常AI闭环；全部源码前置门通过后一次构建、冻结矩阵、清理与交接。

## Verification strategy
本轮小型隔离tmp/storage-boundary-cli-20260912，每阶段独立子目录，视频流式解码，最多关键帧/contact sheet，阶段teardown。性能验证串行；Qt测试offscreen逐文件隔离，完整全仓取消maxfail。不动正在工作的进程。所有外发仅既有配置及用户授权的合成/指定请求安全派生数据，不记录密钥；正常新三稿最多三轮，局部子请求独立有限预算。视觉由Astra直接读本地图像。

## Decisions
本轮用户明确重新授权cfd/fbbc/df50安全派生外发及新三轮生成，上一轮拒绝与次数上限不构成本轮授权缺失。仅在实际审批仍拒绝时记录具体原因。本轮要求优先回收大文件，历史“全部tmp永久保留”约定被替代为最小证据+SHA+来源。

## Findings
- 长段实屏追加：1000条（前两条1s，随后50ms）native最初543个空白采样，定位到cue选择用视频帧、原生可见性用更靠前平滑播头的混用；统一单次帧事务后独立重录1000条全部可见、0错帧，1000条均实际采样、精确seek通过。静态/HTML修后仍100/124异常，首1s交界通过但极短cue仍有GUI→mpv投递迟到。当前原型把已准备好且不重叠的source区间首帧交给现有mpv观察线程投递，8项上限，旧GUI发布/删除做cue校验，30个边界/取消/seek/重叠单测通过，实屏验证进行中；不能先宣称原型成功。三路正式4秒导出各240帧完整解码，各13边界帧通过。
- 压力录像字幕ROI右端包含Qt边框1列，产生固定221个白像素的空段误报。已直接读取异常局部确认紫色视频没有正文，只在最后一列有白边，探针排除两列边框；真实旧A/B、空白采样仍保留。
根路径C:/Users/12/Desktop/2ByteASR及其tmp都为普通目录，无入口reparse。当前发现用户其他工具ffmpeg工作，与仓库/tmp无关，不干预；未见本仓库测试/渲染/Provider/PyInstaller进程。
- 新无动画60fps WGC实屏复现HTML：第54–59帧A，60/61帧仍A，62/63帧0正文像素，64帧B；真实内嵌帧号解码100%，不以Clock冒充视频PTS。日志同时有A画布hide/REMOVE与owner NONE，B像素晚约35ms才提交。普通native同场第60帧B，13边界帧通过。静态也观察到晚B，分类器最初误用了seek换图瞬间污染的参考帧，已改为稳定暂停20帧的参考，旧错误统计不作为结论。
- 正在实施：32MiB真实首帧缓存/独立预取浏览器租约，按项目/映射/样式/viewport/hash匹配；Web绑定纳入所有权身份；及时消费actor缓存/取消重复16ms排队/同Clock边界deadline。初步预取关闭空白，但仍晚B1–3帧，未宣称首帧通过。后发现75ms心跳才排空已到达mpv事件，现非阻塞事件排空+观察年龄补偿正在实屏复验。

## Progress
- 收尾清理完成：最终前清单54,921,339,504分配字节，按v3精确待删表执行，删除37,585文件/10,938,347,056分配字节，4,146个占用文件跳过。最终清单44,022,965,312分配字节/660,837文件，扫描错误0/reparse3849保留。累计删除88,905,413,608分配字节，较初始tmp净减59,528,760,632字节；验证期间新增37个测试venv14,796,990,512分配字节按原禁删规则保留，额外询问尚未获授权。未强删字体、未停止系统服务。六个保护文件/hash与生产源码93ca5591…一致；[收尾证据](../../reports/archive/2026-09-12-storage-boundary-cli/evidence/teardown/summary.json)。
- 最终309文件主跑冻结HEAD9cc8544/SourceSHA93ca5591…期间未改源码：2699passed、0断言失败、0JUnit错误、1skip，另test_studio_performance_design进程访问违规（无JUnit，单独计入失败）。p6依赖的旧tmp媒体缺失现改为1秒真实自生成视频并实际concat/ffprobe；诊断测试保留模块QApplication至fixture清理结束。两完整文件最终15passed。按文件最新结果合并2702passed/0failed/0errors/0skipped，来源明确是两轮；原完整/所有定点共10轮的2134份日志与JUnit已无损压缩归档约1.70MB，全部编译/卫生通过。生产SourceSHA未变。
- 正常源码交付验收：P6.2全部22门；57.55秒native/static/HTML导出各通过，耗时12.455/31.323/118.573秒。独立PyAV完整解码各3453帧、全帧60fps PTS严格递增、音频SHA一致、三张尾帧不同、20句hold正文存在。真实取消27门通过，932.554ms，目标旧文件SHA保持，渲染临时目录与应用子进程清空。
- 1ms空隙生产三路导出各240帧全解码，各13交界帧全部通过（帧60为空、61为B）。新双说话人WGC覆盖24fps/20句、30fps/100ms空隙、60fps/1ms空隙、59.94fps/100ms重叠。静态与HTML后两空隙场景连续通过；24fps HTML20句通过、静态2个旧cue采样；重叠静态/HTML各6个采样只显示单cue。暂停检查原混入之后scrub过渡，现按绿色标记对齐记录阶段，在独立analysis-calibrated目录分析：12路精确seek与scrub全部通过，原失败仍保存，IoU0.4不变。标记对齐另有未测点击/显示延迟，不能把单帧间隔当总误差上界。
- 双说话人native的B播放时出现重影，已用播放中mpv内部截图直接复现（排除Qt/WGC单独造成）；暂停参考/精确seek均正常。白字4287→4934，bbox283×34→289×38；正文为B，但严格mask门不通过。原native1000通过明确为单说话人60fps，不能泛化。入口studio_mpv.set_subtitle_file / gpu-next的动态ASS平面，证据native-ghost-probe与native24-reference-diagnostic。
- 严格连续播放light独占：224cue/2轨/25.995s/150%DPI，边界P99=43.3909ms，移动max=50.1382ms，心跳max=36.9174ms，边界-普通P95=13.1607ms，四门仅心跳通过。详细探针原MSG.hwnd拼写错误，已修hWnd并独立r2；详细模式仍四门失败且存在观测开销。prepare_window P99=19.3749、html_prepare_gui=14.3279、apply_playhead=17.5534；最差70.5998ms窗GUI停在position_changed同步链，同时caption-prepare执行MotionSpec重复校验/快照hash。GC该窗0.79ms，不足解释全部。下一入口caption_playback_cache._work、resolved_caption_style.resolve_caption_style及GUI信号链，不将coarse thread CPU=0解释为已证明native等待。
- 追加复测：r5为206通过/5失败；r6为120通过/2失败，Studio UI 75项完整通过、recipe7/HTTP13/startup4/几何3通过。最后两个夹具按canonical混音模式和后台结果应用完成条件修正，r7两项通过。此前全量r2的失败已逐项定点复验，全仓最终完整运行尚待真实验收之后，不把增量拼接称为同次全仓通过。关闭页面期间libass几何测量仍在工作时，结果发向已删除QObject会二次抛错；结果与发信分离，仅丢弃失去接收者的结果。P6.2正常入口22项全部通过。
- 回归执行器里程碑：`run_tests.bat` 改为逐文件独立进程、offscreen、每文件独立 QSettings INI/APPDATA/TEMP、断外网并拒绝真实 Provider CLI，完整收集不设 maxfail。Windows PS7 的 PSMODULEPATH 污染已排除；environment_preflight 单文件预算1800秒，selector产物目录哈希缩短，修复 >260路径 DLL 导入失败。完整r2为2570 passed /98 failed /2 errors /1 skipped，另p5与qwen文件超时；r3定点540/56/8/0；r4定点391/27/0/0且零超时。均保留原始失败，不合并为一轮全量通过。
- 真实回归缺陷：MainWindow延迟回调绑定QObject生命周期；recognition_launch_cue允许空图元；HTTP收尾异常不再覆盖正文且总会释放等待，length截断保留批拆分分类；startup自检提取到独立模块并修复domain_terms导入顺序；空选框不命中手柄；显式项目库根目录不再因祖先名tmp而全被过滤；候选操作按窄宽度换成两列并按实际换行高度更新列表项；recipe校验原被误放在visible_cues的return后，现移回validate，保存无效recipe拒绝且原文件字节不变。音轨A2失败进一步证实fixture直接改派生A1.enabled会被AV规范化恢复，已改为canonical VideoClip.audio_enabled，未因此修改音频生产路由。
- 过期fixture更新依据：当前字幕选择由用户编辑所有权保持、Undo恢复删除前选择；ruler左拖为scrub而Shift/中键为pan；暂停保持传输倍率；样式控件28px；单句命令在溢出菜单；字体ASS数值经度量换算且输出保留两位；波形局部path可跨纵向平移复用；ffmpeg/PyAV叠加直接读原codec；Web worker按GSAP显式时钟流式输出并保留原motionSpec；三稿不再自动回退，失败写ledger；严格修复使用patches/candidate_index/path/value；主题操作必须匹配generation。未删除测试或提高性能上限。r5正在验证，10000条Ctrl+A独立剖析28ms、T4 25.6ms，整文件r5原门已通过，r4 111.8ms失败仍保留。
- 长字幕源码实屏：180px长句和显式三行×native/static/HTML×125/150/175/200%DPI，四档各128、合计512门通过；Astra已直接检查175%三路两组原生截图，正文未裁切、字号保留、选框覆盖真实光栅。125%首轮实际DPI与目标不符，未进入几何验收；固定主屏并记录DPR后独立r2实测1.25通过，原失败保留。HTML自身对齐/行距按作者CSS，Native/静态同共享字体度量；不把不同主题外观称作像素完全相同。
- 高级交接继续实测：后台首帧队列1000次实际投递，静态先从100降27再8，最新发送前事件消费/重复PNG抑制轮为27；HTML124→74/78→39。最新均无持续空白、仍有首帧旧cue；排队通常<1ms，部分IPC确认1–18ms跨刷新。保留严格未过，未使用提前显示B或延长A的时间补丁。将剩余同步限制与mpv真实PTS/原生呈现接口一起记录，不以单次最佳8冒充零错帧。
- 首轮全仓307文件全部结束：JUnit2486 passed/134 failed/52 errors/1 skipped，71文件非零；环境preflight在300秒中断且无完整JUnit。新增执行器的共享设置目录、multiprocessing未保护入口、Qt销毁后排队回调导致部分错误。已改成每文件LOCALAPPDATA/APPDATA/TEMP、QSettings INI、main guard与关闭回调守卫；当前开始309文件完整r2，原轮不作为最终健康结论。发布卫生已通过2362候选文件：两脚本私有绝对路径参数化，25个既有正式示例MP4共25,306,941B用精确SHA/2MiB单文件/32MiB总量清单验证，其余媒体限制保留。
- 扩展边界发现真正1ms空隙暴露ASS厘秒取整、Clock样本帧与发布路径差异。现ASS使用有限毫秒alpha envelope；同Clock观察年龄推导CFR帧，提前打包透明裁切BGRA并由mpv actor原子提交。static gap1实屏第60帧None/61帧B；HTML 30/59.94fps及100ms间隙原本各晚1帧，补齐HTML原生raw预取后独立重测通过。70边界回归通过；完整长cue/双轨/seek/export矩阵继续。
- 本轮正常Grok三轮额度用完：1c41e1a98159487a8ab6bc91b1e4ff7c总89.391s超时；f155db1789384511ab6efffa30274252总300.187s无正文；93bb28c142df46b8b0d7b053e2cf9700主调用约498s返回三份缺失HTML/CSS实层的JSON（不是可用主题），单候选子34c0ab9525714094bbf78975e7cc9714又65.203s超时。共4次Grok调用；三稿15帧/选择/应用/保存/新进程重开均未进行，不发第四轮、不构建。本轮Grok独立明确授权已收到；用户原300s配置字节保持，第三轮900s仅隔离验收配置。
- 主Grok原始stream终态补回账目：内部request22c3c913801d40819665e30681f06df7，session01a09547-a364-7f83-88b3-4cb22ef4f6bd，输入16868/输出33368tokens、费用0.07956272美元；其他超时调用费用未知。CLI输入文件通过并不等于输出长度/模型质量通过，应用估算不冒充服务端用量。后续已分别留存主/子invocation，子修复按剩余总时限有界，未再真实外发。
- 长句显示层保留原文/显式换行与字号；180px夹具软换行至2行，HTML/Remotion真实像素、薄字体描边和修复预算共32回归通过，TS类型检查通过。旧661b稿消融证明默认fill→stroke使Cubic11细笔画被深描边覆盖：A 994→6510、B2566→6790、C2565→6805白像素，各稿alpha范围/数量原样不变；宿主默认改为stroke→fill，尊重显式顺序/透明填充。Astra直接读三行消融图；作者左上定位仍不是合格设计。
- p24b/round19四旧失败的兼容snapshot和当前定时器/viewport fixture已修复，相关9项通过。全仓307文件逐文件隔离开始，禁止外网/真实账户CLI，全部失败继续收集、没有maxfail；环境preflight文件300秒不足以完成真实离线venv安装，将延长该集成文件的执行上限后完整重跑。正在处理既有fixture契约和Qt失败时资源清理。
- 已读取完整续接请求、AGENTS、架构总览、对应正式交接，确认入口HEAD和用户修改。开始存储清单与df50提炼；未删除、未请求API、未构建。
- 清理里程碑：131,226文件/77,967,066,552bytes实际释放，tmp实际103,551,725,944→25,774,365,632bytes。1,464占用字体跳过，507reparse未触碰。175大型日志/JSON先无损压缩并核验SHA；删除清单逐文件SHA归档。保留8.886GB权重、5.707GB旧包/来源未证实媒体、原稿/唯一失败证据/Git/venv；新审计含于after。证据docs/reports/archive/2026-09-12-storage-boundary-cli/evidence/cleanup。
- df50首轮三稿未启动模型：旧适配器把prompt与base64截图和重复schema塞进argv，Windows实际转义长度44,358 UTF16，应用低估为39,686，超过31,500内部门。原图1920×1080/311,221bytes被缩到256×144/6,001bytes仍失败；不是局部修复也不是模型上下文拒绝。原稿来源及摘要SHA保留，待预算改造后安全重放。
- 新测试缓存后台像素/字节上限/项目版本隔离/关闭丢弃/1ms真实空隙，与既有Clock和被动cue19通过。扩大至Web身份21通过1失败，旧断言禁止任何.ready误伤既有暂停字体几何等待；已收窄为禁止动画逐项await，保留document.fonts.ready契约，待复测。本轮真实Provider调用仍0，未构建。
- 首个边界实现里程碑：boundary-observed-r1 HTML13帧通过；独立boundary-three-r1 native/static/HTML各13帧（54–66）全部正确，首个1000ms媒体帧60均为B，没有NONE或旧A。直接读图确认。42局部回归通过；旧.ready断言最终按现有带timeout的Promise.all并发pause与字体等待契约修正，仍禁止串行await animation.ready。现扩展完整矩阵，不把短场景通过扩张为全部P0通过。
- 预算/聚合里程碑：官方Grok .json prompt-file解析在本机1.0.5经空数组负向验证；df50同prompt SHA离线生产路径argv10,671，文件110,648B、960×540 JPEG68,982B，schema保留且payload已清除。五操作/输出预留/局部裁剪、独立错误聚合、精确stage与元数据本地事务、一次leaf/CSS值patch和单候选再生成；60项回归通过。
- 历史真实API：自动审批第一次拒绝出站后，用户在当前对话直接确认api.deepseek.com/v1/chat/completions的cfd/fbbc安全派生修复授权。cfd real-r2一次子2723c074/HTTP f80848f3-e741-4206-bc58-11f16e3a26c8，3.375秒、7字段、1707tokens完整通过。fbbc real-r1子e4c8709d/HTTP6bac5952-e44b-4caa-915f-16aaa1bce210，5.187秒、2589tokens，模型把schema对象放入常量值，严格拒收。确定性元数据改为本地事务后real-r2子394595ee/HTTP cf832857-4ac4-4963-b6ec-eaebe14f8fa8，1.656秒、2数字、625tokens完整通过。合计3真实调用，原稿和配置未改；接口无美元费用。并非视觉验收，未应用用户工程。正常新三稿尚0/3。

## Blockers
Grok本轮三次正常生成额度已耗尽，不能追加第四轮；无合格三稿，故AI15帧/应用保存重开和最终新包均未执行。严格像素与连续播放仍有上述实证失败，plan保持active。旧HTML完整参考清理后不可按原文件重测。新增37个测试venv仍按原“不得删除虚拟环境”保留，额外删除请求已有可审查清单，未经直接授权不执行。DeepSeek原外发审批阻塞已解除，三次真实历史重放完成；没有再请求该权限。
