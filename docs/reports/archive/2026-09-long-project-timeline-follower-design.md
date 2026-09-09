# 真实长工程、视频 follower 与 AI 主题交接（2026-09-09）

> 最终状态以[2026-09-09强制收口交接](2026-09-09-long-project-closeout.md)为准。本文为按时间追加的诊断记录；此前“r8正在构建/继续r9”的文字均为历史计划，r8已完成、r9未开始且本轮停止。所有失败证据保留。


当前事实源为 [PROJECT_STATE](../../PROJECT_STATE.md)。本报告保留诊断与基准证据；构建/冻结验收结果在末节追加，未通过项不能由单测或最好样本覆盖。

## 1. 基线、保护边界与复现

- 入口 `5aad3d1`，运行源码 `ad3dc5c`，分支 `feature/subtitle-studio`。入口 tracked clean，仅既有 `dist-prev-8f242df-prebuild/` 未跟踪。未 reset/clean，未清理发布卫生旧问题。
- 旧 r3：`dist/studio-reliability-20260908-r3/2ByteASR/2ByteASR.exe`，9,533,249 字节，SHA256 `6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3`；结束前再次读哈希一致。旧主题、录播、工程、用户配置、CLI 凭据未改动。
- 只读 FLV：`H:/record/Bilibili/Bilibili/企鹅带带北极熊/2026-09-06 15-05-35 洛克！S3开门大吉！.flv`，12,401,571,998 字节，10160.334 秒，2560×1440 H.264 60fps/AAC。
- 1225 条真实字幕语料来自 `tmp/studio-polish/20260907-120815/fixture.2byteproj`，**另一场录播**，不是本 FLV 的 ASR 结果。每个 fixture 的 provenance 明示此差异。字幕主题验收另用明确的示例句，未伪称真实语音。
- `.venv-main` Python 3.10.11、PySide6 6.9.2、PyAV 17.1.0；32 逻辑核、RTX 5070 Ti。所有测试设置、工程、日志、缓存仅放 `tmp/`。Qt/播放器/FFmpeg/构建和 Git 由主代理串行；子代理仅只读审计。
- 性能入口 `scripts/verify_long_project_headed.py`，mode 为 timeline/followers/endurance/transitions/ai。每次建立独立 tmp 工程，读取真实媒体，headed Windows Qt 鼠标事件、实际 mpv/PyAV/Chromium；实际原生截图不用 QWidget.grab 代替。QWidget.grab 仅记录控制面板。

## 2. 时间轴两秒卡顿

GUI 热路径曾同步冻结工程/JSON，连续指针更新反复 exact seek；不可读窄 cue 仍做文字布局，预热/隐藏页清理与拖动争用。基线 py-spy 在 `tmp/long-project-baseline-profile.json`。

修复：可见 cue 索引、窄 cue 省略文字布局；波形 LOD mmap/有界 tile；手势静态底图；16ms latest-wins、单个粗 seek 在途、松手一次 exact；向后手动 seek 不再当异常循环并同步冻结日志。附近 8 cue 分批预热，播放/拖动让路，隐藏模型页清理延后。

| 源码样本 | pan GUI p95/max ms | scrub GUI p95/max ms | seek 次数 |
|---|---:|---:|---:|
| 基线 `101535` | 23.24 / 35.25 | 1484.83 / 2447.34 | 929 |
| 首次修补 `102914` | 16.25 / 27.23 | 33.94 / 62.35 | 122 |
| 阶段样本 `120745` | 13.78 / 26.08 | 34.37 / 96.66 | 120 |

时间戳目录均为 `tmp/long-project/20260909-HHMMSS/`。该轮各 60 次 pan/scrub/wheel/Shift-wheel/放大 pan；scrub 120 次为 60 粗 + 60 松手 exact，不积压旧请求。wheel/Shift-wheel/放大 pan GUI p95 分别 14.85/14.75/10.85ms。pan paint p95/max 11.24/23.64ms，scrub 10.15/49.63ms。

松手后 9.67ms 真实点击播放：目标视频帧 155.40ms，首个位置进展 682.68ms；原先正在播放时拖动后自动恢复：目标帧111.07ms，进展659.22ms。视频已就绪后还在等待现有音频 readiness，不能称“立即恢复”全通过；按用户约束未改音频端点或共享图。

## 3. 真 PTS、四秒延迟与边界

旧管道以 requested + 帧序号伪造 PTS，半帧晚帧丢弃在高倍速可持续饥饿，改速又重启。真实媒体首帧 raw PTS=17ms，container origin=17ms，source=0ms；未发现固定4000ms偏移。不再通过加减常量补偿。

新 PyAV 常驻进程保留原始 PTS/DTS/time_base/container origin，ClipTimeMapper 统一项目→源时间；单 PlaybackClock，decoder不自创时钟。速率指令更新同一子进程，8 codec threads、16帧解码队列、1帧mailbox、2原生上传buffer。预览像素按 viewport×DPR×transform 计算，1.25倍采样、128…1920/1080有界；V1及导出质量不变。SAR/旋转/镜像在显示转换处理，9种实际编码与FFmpeg像素对照通过。

`tmp/follower-native-pts-a.json` 保存原始包、请求/接受PTS、首帧和PID：热切1→2→3→4不重启。原 FLV 一小时处容器seek约1013ms/首帧1100ms，**冷800ms门失败保留**。无损索引只写tmp：`tmp/follower-cold-warm-indexed.json` 的0/611234/5080167ms，进程冷首帧163.84/296.70/305.94ms，暖30.67/124.26/168.79ms；OS文件缓存未清，不称物理磁盘冷缓存。

源码60格 `114917` 的25个原始target失败未改写：24个将SMPTE分号drop-frame当普通60fps时间码，另1个零点引用旧generation。正确换算需扣 `4×(总分钟数−总分钟数//10)` 帧，实际V1目标±17ms内。中点约5秒是测量标签差异，不是源时间固定漂移；冻结矩阵负责独立复验。

边界 `120541` 原检查4/4却有1436.84ms空层：预热打开raw FLV，切入再次打开indexed.mkv，opens=2。统一预热/活动路径和seek token、首次绑定采用已完成索引后，`122545` 新增250ms门，5/5，右侧首原生帧121.876ms，两路starts=opens=1/failures=0；V3显隐恢复130.069ms。右片项目4538ms→源3666310ms，2倍片段映射正确。

## 4. 高倍速性能与统计口径

最初 `102400` 三轨4× 两follower各仅1帧，3×有0fps。首次五分钟 `104639` 去重ACK33.37/33.68fps，p95 61.84/62.75ms、max264.83/270.42ms失败，不能以53.72总ACKfps冒充独立视频帧。

`tmp/long-project-publish-profile-r2.json`：隐藏模型页tmp扫描717/4108活跃样本、管道二次像素复制390、actor重复Path.resolve75；延后扫描、QImage只读memoryview免复制、路径解析退出热循环及完整ACK契约后，源码 `111605` 三轨4×连续300.105秒：

| 路径 | 去重原生ACK fps | p95/max ms |
|---|---:|---:|
| follower 1 | 37.498 | 45.909 / 120.978 |
| follower 2 | 37.570 | 46.982 / 120.040 |

原始summary还含V3尾部233.329ms，跨入截图操作；保留原JSON，在播放window内另算。GUI p95/max14.89/107.39ms，CPU总/主峰值505.7/127.2%，GPU/解码器12/46%，显存4460MiB。CPU 100%=1逻辑核；GPU是整卡，非本进程独占。

独立呈现计数：accepted、overlay_id=0、applied_at在真实phase窗口内，再按每clip `(generation,epoch,PTS)` 去重；N帧fps=(N−1)/(末ACK−首ACK)。**ACK证明mpv接收，不证明显示器扫描。** 原生截图、解码回调、GUI心跳分别报告。V1直接mpv路径无overlay ACK，不能填0fps或用GUIfps冒充。requested−PTS是源时间误差，4×墙钟意义需除4；不是音频同步漂移。新完整冻结各倍率表见末节及机器可读指标附件。

## 5. AI 原稿失效的五层原因

固定原稿 `tests/fixtures/death_stranding_original.txt`，27797字符，保持用户原文。没有替换成内置主题。

1. Python默认 `.wt-cue { inset:0 }` 与作者bottom安全区冲突，铺满上部；Remotion又用inline inset覆盖作者left50%/transform并增加flex包装，构图分叉。
2. sanitizer移除了SVG gradient id；晶体引用失效，材质变平。
3. LIVE沿用上部32%裁剪和固定72帧/镜像兜底，舞台与持续/退场信息消失；Remotion未等待共享WAAPI seek完成，曾只在首帧或中段显示底板。
4. 页面导航未重置screencast、后台页ready不结算、多消费者争抢compositor可见性，真实页面有内容但UI长时间“渲染中”。现按消费者独立headless window共享browser，统一时钟驱动与结算，初始CSS强制paused。
5. 失败fallback/旧pending可以覆盖当前主题，导出横幅和回调缺少request/project/hash/operation归属；旧成功提示误导当前导出状态。

修复保留SVG id、完整舞台、原始相对布局和动画；共享驱动适配短cue（动画80%、保持20%），导出逐帧等待。原文自身仍有设计缺陷：petal3/4在idle复用0/90度动画，保持期四瓣可能重叠；文字跟货箱下沉，未独立向上蒸散。属于作者CSS语义，未暗改原稿；固定主题的全部审美承诺不能因此标“全达成”。

## 6. Compiler、请求状态机与档案

同一冻结provider/model的17项brief→三轻量概念→6项本地评分选优→仅最佳完整主题→代码门→真实六帧/3秒动画→最多一次合并定向修复。禁止静默降provider/等级；完整raw（含部分输出）与各阶段耗时落盘。总预算默认300秒、最多600秒；有限repair，渲染基础设施错误不浪费模型重试。当前传输不支持图片时明确“未进行视觉模型复核”。

ThemeDraft冻结request/generation/cue/text/speaker/scope/provider/model/theme JSON和hash；回调再核对operation/project/关闭状态。新生成、渲染重试、取消、忽略和关闭会停止旧动画并作废旧回调。真实验证通过后才应用/保存/导出。工坊只取消自己拥有的请求；纯导出不套用工程。自动及按钮批量应用中途失败保留可导出的已验证草稿，项目范围应用不再替换草稿身份。

质量门检查DOM/computed style/可见像素/透明度/动作有限且使用dur；六时刻0.06/0.30/0.72/1.74/2.49/2.91秒及100/300/500ms短cue、长中文、长speaker/无speaker。真实staging HTML按字节验证后原子发布，重读theme.json/theme.html重新渲染和导入。导出开始/失败清理旧成功横幅，失败保持有效主题，重试恢复。

真实当前用户模型 `google_antigravity/gemini-3.8-flash-high`：`tmp/compiler-current/20260909-115825` 三方向+完整主题+一次修复204.6秒。两轮被旧plate检查误拒：2px `.wave-bar`/`.bar-2` 被bar子串当底板，实际cargo有2/6层渐变。检查改为字幕占位符祖先；保存raw重放 `120514` 完成六帧/档案，不增加模型调用。自身读图仍发现金环占半屏、`.cargo-line nowrap`长中文风险，旧规则通过不冒充审美通过。一次额外具体修复曾被自动审批拒绝；已准备明确载荷，用户随后授权该一次请求。实际结果见末节。

## 7. 原稿像素、动画与回归

- 源码 `121131`/`121746` 原稿31项通过：6个native目标时刻核对worker/content key/cue ms/ACK，暖110.88–149.19ms，草稿60.60fps/p95 27.70ms。冷页首次426.75ms单列，不冒充暖指标。
- `123556` 两个真实应用按钮加入后33项通过；首次slots实例故障注入失败 `123501` 保留，改类方法临时注入并finally恢复。scope实际调用计数在冻结复验中再次断言。
- `tmp/death-stranding-frames/20260909-121234/`：实际透明ProRes4444 MOV 113,604,643字节及真实FLV合成3秒MP4。全部90帧对LIVE最大可见MAE=0.217702/255。首版中帧丢层、r2仅frame0失败都保留，初始CSS暂停关闭首帧竞态。6帧比较0.073/0.110/0.107/0.169/0.133/0.078。
- `tmp/final-targeted-b.log`：40项compiler、主题身份、provider和实际音频图回归通过。`tmp/video-final-tests.log`：23项旋转/真实解码/多轨/drop-frame通过。`tmp/video-ack-regressions-r2.log`25项actor/管道通过；时间轴15+2项通过。集合有重叠，不累计冒充总数。
- `tmp/p68-final.log`：20通过2失败。用户指定 `ai_preview_centered`、`ai_preview_real_motion`、`ai_recipe_semantic_richness_retry` 三项均恢复。剩余transform鼠标字段断言和analysis源码字面量检查未过，不称全绿。
- `tmp/theme-typescript-final.log`：TypeScript noEmit通过。正规 `run_tests.bat` 编译通过，pytest到6%仍有已有accuracy失败，90.191秒结束，自有进程树回收；不是全量通过。basetemp反斜杠误解成根目录名称，核对后整体移入 `tmp/long-project-formal/misparsed-basetemp` 保存，未删除。发布卫生仍3项旧备份/旧脚本问题，不越界清理。

## 8. 交付状态与证据边界

冻结r2的初始目标门连续在 `124305`/`124509` 失败（其余边界/显隐通过）。单独512宽冻结worker仅332–352ms，不能覆盖实际GUI尺寸。`tmp/profile-frozen-start/` 只读py-spy证实带padding的viewport走 `to_ndarray()`，卡在NumPy二进制模块加载并被5秒heartbeat杀死。`4b7c3b0`改为memoryview逐行打包，Pillow负责旋转/镜像，不在视频子进程加载NumPy；新增318宽带padding的精确像素/禁NumPy测试，与9几何+4管道共14项通过。失败r2包保留，独立r3重新构建与验收。

授权修复最终结果：本地 `tmp/compiler-current/approved-payload-proof/` 已逐项证明主题与获批载荷一致、trace只本地取末稿，审批随后放行。唯一一次CLI请求 `tmp/compiler-current/20260909-124127` 耗时28.063秒，工具权限提示后空响应，`refine_failed`保留原稿；未增加CLI权限/未再请求。原result的network_requests_this_run=0仅因计数在成功返回后递增，**实际是1次尝试、0份返回正文**，不是零调用。此候选定向修复及审美门仍未通过，不影响用户固定原稿的本地渲染/档案验证。

源码里程碑：ec25237（时间轴）、a164222（PTS）、46fe312（像素/ACK）、0535c17（原稿布局/时钟）、b9b9e1b（Compiler）、d611e58（状态/原子档案）、5166131（边界/90帧/验收）、8beaa61（真实应用按钮）。首个r1构建主动停止，避免审计漏口版本作为最终包。其后4b7c3b0修冻结padding，7a1265e修同轮合成/重复hash/验收采集与关闭；独立r4包及最终冻结数据见下节。

人工gate必须使用完整onedir新包打开用户自己的长工程：连续pan/scrub与松手播放体感，多轨1/2/3/4×、显隐和片段边界；听感、V1显示器扫描、主题与游戏画面的遮挡/审美需要真人确认。没有采集同录播真实ASR工程、OS冷盘缓存和新OAuth；均不借当前自动化结案。

## 9. 冻结r3失败与测量器复核

[完整r3数据表](assets/2026-09-long-project/frozen-r3-tables.md)、[机器可读分布](assets/2026-09-long-project/frozen-r3-metrics.json)保留原失败。125325边界5/5，125344原稿33/33，125410时间轴通过；125508目标门60/60但不等于cadence通过，最终退出3221226505。日志只到audio_begin，两audit直接quit绕过MainWindow异步关闭。7a1265e让既有close_ready完成，明确记录close_cleanup_completed/audio_idle并要求进程exit0。

130310冻结三轨4×300秒：ACK36.03/35.85fps、p9548.00/52.87ms，max383.49/397.76ms，真实失败。225秒长帧与画布尺寸600×338→600×337及content重排同刻；除该事件仍有V3 p95约52ms，不能全归因采样。profile有903个MainThread样本：重复stable_hash55样本、audit每秒递归psutil.children30样本。已将快照hash合并为同次tick一次（不跨tick缓存可变字典），进程采集完全移到已有后台线程；同轮V2/V3到帧给2ms有界合并机会，不让V2同步合成阻塞V3的poll后再等12ms。

源代码13105630秒后续：36.75/36.78fps、p9543.66/47.71ms、max135.68/141.95ms，正常关闭audio_idle。131329合并后30秒36.34/36.41fps、p9545.82/45.33ms、max202.78/153.74ms，原生总发布50.86fps，减少重复上传。48项快照/撤销/多轨回归及9项多轨映射回归通过。短复验只为验证方向，最终冻结五分钟另报。

矩阵三轨远处起播最长3.418秒：视频目标265.75ms已到，两follower同epoch READY；同一FFmpeg PID在等待阶段连续单核90–95%，mpv/followers近0，公共Clock尚暂停。音频预览仍canonical原FLV，视频已用无损indexed.mkv。保留用户要求的独立音频endpoint/共享图，本轮未改音频路径或绕过代际/PCM准备门；这是明确的起播限制，不归咎follower解码。新audit分别记录start（含音频telemetry）和完整5秒/300秒实际运行窗口，不再把暂停时间混入steadystate，也不删除start等待。

## 10. 局部授权、真实导出与空间回收

用户于本轮明确授权`tmp/audio-preview-index-proposal.patch`：仅`_multitrack_audio_layers`返回的新字典采用当前工程视频已激活的索引，读取内存映射；未改audio_engine/endpoint、共享graph、规范源路径或导出，未从音频触发索引创建。18fb718。源码135712深seek位置20格/63门全部通过，首进展10.11–79.83ms，实际audio telemetry指向唯一共用index。其余根因分开处理：9dbaf5f以mmap复用视频RGBA双缓冲，跨epoch不提前覆盖等待ACK的槽，明确停止发布线程；1项真实文件读取/迟到ACK/释放mapping回归通过。

生产命令PCM12格：0/249/250/611234/5080167ms×1/4共10格逐样本完全相同。尾部10159900→10160300ms的1×索引PCM与raw去掉前8个立体声采样帧后完全一致，差0.166667ms；4×经两级atempo后波形不同，保留严格失败。追加`tmp/audio-tail-reference/20260909-140358`：末尾131个AAC包payload SHA256全部一致，扣17ms容器起点后的PTS最大浮点差1.82e-9ms；从10158000ms连续解码至EOF，两路878528字节完全相同，包含最后一个样本。证据排除尾部内容丢失，但不能由此把直接seek的12格写成逐样本全过；亚毫秒落点及近EOF4×试听仍需明确口径。

真实导出按钮：133259首次实际默认源规格1440p60/180帧，Remotion默认8页并发令animation.ready超时。0784935把WebTheme单段页数和所有分段总页数都限制2，保留ready屏障和画质。133857同默认源规格实际按钮成功，34.454秒、MP4 1555217字节、透明MOV缓存737571489字节；其审计却自行按30fps重算props，导致缓存查找门失败。现只读观察生产export trace所指真实props，134657真实720p30/90帧37门通过并保存MOV。正式composition props此前还遗漏speaker，手写CLI对照曾额外提供speaker而未暴露；已补传snapshot.speaker，必须在新r5实际成片重新核对。

短cue质量门新增15%/95%实际截图与浏览器诊断，连同已有50%中点覆盖入场/保持/出场，不把中点正常称全时段正常。p68两旧断言已按当前行为验证：位置写cue.transform并一条撤销/共享style保持不变；禁用模型真实返回空并发出MODEL_SKIPPED。27项相关回归通过，进一步14项canonical图/真实音频成片/索引fallback/speaker/buffer契约通过；原20/2失败仍保留。

空间：按用户明确请求，删除14份重复或未完成的11.54GiB录播索引，释放161.54GiB。仅保留103751的共用index，tmp从约195GiB降到33.38GiB，C盘可用213.16GiB；日志/JSON/关键截图/已验证成片与旧EXE均保留。[逐文件清理清单](assets/2026-09-long-project/cleanup-seek-index.json)。旧验收日志中被删的cache路径属可再生成中间物，不改写历史日志；复跑统一指定保留的seek-cache。后续子进程TEMP/TMP也隔离到当前验收tmp。


## 11. r5/r6失败与r7进一步修复

r5导入原稿时，正常首帧未进入快速通道的解码缓存，就绪门会等不存在的第二帧约30秒；现在使用实际解码首帧满足相同门，不伪造ready。导出speaker统一为显示名。LIVE按完整构图缩放至960×540等量像素预算，保持stage和作者定位；V1/导出原规格不变。

r6 `145234` 原生连续1.7秒1×/2×分别41.38/37.89fps、p9543.58/46.77ms，均超过40ms。随后每倍率扩至5秒，保留失败；`151032`主进程采样1881个活跃样本，MainThread1335，其中正常app循环962，HTML sanitizer385。路由与诊断每tick重复解析原稿造成GIL争用：改为128条有界不可变字符串清理缓存，修改字节仍安全重验，不缓存可变主题DTO。SVG字段映射预计算；Web读唯一PlaybackClock的当前presentation位置，避免把GUI缓存snapshot的滞后当漂移。

`151604`原生1×56.95fps/p9526.03ms；2×49.70fps/p9530.44ms，但原稿cue约5.14→5.65秒发生255ms空档，与前轮251ms停顿时段一致。主GUI与Clock仍推进，native前后处理均约8ms，CDP回调间隔271.57ms。不能归因GPU或声称Chromium内部根因已证实；已有边界证据定位为浏览器推帧上游。100ms无推帧时从同一仍在运动的页面抓真实新图，保留Clock/作者动画，不复用缓存位图；控制代际、page/generation、捕获时间下界防旧screencast覆盖，取帧await期间同cue seek也会丢旧图。

`152209`源码5秒×2连续原生14门通过，2×48.53fps/p9529.27/max207.79ms，新消费者首351.75ms另报。此前的同页门失败是600条metrics截断，改为跨阶段累计并保持原失败文件。43项针对性回归通过；另一次旧round24条带测试5失败/27通过保留在tmp/r7-final-tests.log，不能宣称全仓绿。

真实时间轴源码`152947`新增静态内容与timing重绘分开统计、每paint实际envelope访问、LOD/顶点、tile缓存累计、指针替换/松手丢弃待发请求；不将这些计数称为libav正在执行seek的取消次数。手动点击首进展285.73ms、自动恢复170.11ms；两路目标视频帧分别约154.5/103.8ms。完整r7冻结结果随后单列，不能拿源码最好值代替。


## 12. r7完整冻结结果与后续操作缺陷

r7 Build Truth：运行831419a，456输入/444原始文件/233归档模块/1spec/2资产一致，11831160字节，SHA256=4427862bd17ba6218e82fa92cd274d57a779a5a5838cef52d288eea51f85f000。全套结果在[汇总](assets/2026-09-long-project/frozen-r7-metrics.json)及[每组合资源表](assets/2026-09-long-project/frozen-r7-tables.md)。

完整60格183/183通过；V1独播、V2/V3独播、双轨、三轨在三处和1/2/3/4×全覆盖。最差独立PTS ACK36.921fps、p9543.778ms、max156.499ms；starts=opens=1/failures=0，decode16/mailbox1/native2有界。CPU树峰值492.9%（100%为一逻辑核），GPU/解码器峰值16/86%，为整卡采样。

五分钟窗口300.0162745秒，不含capture：V2/V3分别10789/10835个独立ACK、35.968/36.123fps、p9547.262/46.910ms、max186.447/183.093ms；解码回调源时间lag p9581/82ms、max570/635ms，完整累计帧而非末256条。lag偶发峰值保留，不等于原生ACK延迟，也未持续累积。

时间轴pan GUI p95/max14.850/53.410ms，scrub34.158/89.174；60scrub发120seek，其他4类操作0seek。手动/自动松手首进展300.427/190.987ms，两路目标帧齐备168.795/112.355ms。pan最大略超50ms目标仍报告。原稿真实UI37门及实际按钮导出1440p60成功，实际透明MOV737516933字节、MP41568032字节。音频反馈27门为独立短素材回归，不冒充长视频验收。

153656连续Web五秒窗口1×57.75fps/p9525.52/max32.42ms、2×45.90/p9529.89/max202.99ms；但其30操作是旧函数调用计数假阳性：操作0缩cue清层、回同cue未重新建立session，后续没有native ACK。不可据旧14项checks说30操作成功。

r8对此增加seek代际首帧身份、真实首帧ACK、当前目标30次实证。源码各次30个目标均有实际ACK，但200ms硬门尚未全满足，162049有208–292ms换字+seek。页面内取消、去除重复截图准备、单seek诊断timer、相同几何不重置均已实现；原始失败保留。取消只能在await边界生效，不能抢断CDP已发请求。

新版直接暂停捕图对r7真实导出MOV全部180帧通过（2560×1440/60fps），可见像素MAE最大0.169055/255：[比较](../../../tmp/long-project/20260909-153803/all-frames/comparison.json)。这是实际透明字幕层比较；最终合成MP4需另查。新运行6b22b27的独立r8正在构建，最终结果以下追加。
