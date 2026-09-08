# Studio 登录、首屏、音频、G 与 Web：第69轮交付证据

日期：2026-09-08。此文件保存本轮修复与失败样本；当前事实源仍为 `docs/PROJECT_STATE.md`。用户明确要求独立报告。所有自动验收为 `real_user_click=false`，新OAuth、实际扬声器听感不能由自动检查代签。

## 1. 基线、保护与交付身份

- 入口：`339215a6cc8ad2dbe259c51c390d80f91cf343b4`，分支 `feature/subtitle-studio`。入口tracked clean，仅既有未跟踪 `dist-prev-8f242df-prebuild/`。
- 最终运行源码：`ad3dc5c97b1fbac51bdc57bc28b12484f7685e12`。后续文档提交不改变该运行源码指纹；最终仓库HEAD以交付回复和git log为准。
- 新包：`dist/studio-reliability-20260908-r3/2ByteASR/2ByteASR.exe`，构建开始时间2026-09-08 23:00:25 CST，9,533,249字节。
- EXE SHA-256：`6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3`。
- Source SHA-256：`11fd6e76d97dd9ba931e9f97f6920dca277068f88881d4dfe91b4d388e6444e9`，442输入。430原始文件、226归档模块递归code object、1spec、2 Balatro资产一致，无build-truth错误；前两类有重叠，不相加计总数。
- 这是带配套运行库的onedir独立包，必须保留整个 `2ByteASR/` 目录。BuildIdentity的dirty来自既有未跟踪备份，并非未入包的产品修改。
- 旧包 `dist/studio-live-20260908-r1/2ByteASR/2ByteASR.exe` 保留：9,432,703字节，SHA-256 `048507e9fd50af5872cc1e6ac6d7d2f7bfb00fa3cba7b4ff5ccb094d40f1a570`。未reset/clean/覆盖旧EXE，未修改用户工程、reports、2ByteASR Projects、用户LOCALAPPDATA配置或CLI凭据。
- 用户授权只读 `H:\record\Bilibili\Bilibili\企鹅带带北极熊`。使用 `2026-09-06 15-05-35 洛克！S3开门大吉！.flv`：H264 2560×1440、AAC48k立体声、10160.334秒；原始流起点video17ms/audio27ms。所有缓存、21分钟测试工程、录音、成片写仓库tmp。未验证完整2小时49分钟文件的自然尾部。
- 请求中的两张UUID截图本轮未找到，未伪造看过；用户文字反馈提供了修复依据。用户已确认保留当前ffmpeg V2 worker。

构建证据：[最终build truth](../../../tmp/studio-startup-audio/build-r3-final-truth.json)、[构建日志](../../../tmp/studio-startup-audio/build-r3-pyinstaller.log)、[汇总数据](../../../tmp/studio-startup-audio/delivery-evidence.json)。交付前再次核对新包与当前运行源码一致、旧包hash未变；长测音频端点PID45880已退出。

## 2. 真实根因与修复边界

| 问题 | 证实的根因 | 当前行为与证据 |
|---|---|---|
| Codex按钮无反应 | `processes.py`在spawn前引用不存在的`subprocess.SW_SHOWNORMAL`，UI又提前报已打开 | Win32显示值1+CREATE_NEW_CONSOLE，只有成功创建后显示等待认证；记录PID/退出码/脱敏stderr |
| `&#x27;`裸显示 | 错误先html.escape，QLabel AutoText又按纯文本显示实体 | 显式PlainText并反解实体；异常可读 |
| AGY CMD闪窗 | 登录允许可见fallback，且无参数AGY不是login子命令 | 直接argument array启动裸agy.EXE，隐藏控制台，不经shell/CMD；保留错误诊断 |
| Studio出现后首zoom卡顿 | 每条Win32消息重新定义ctypes MSG/POINTER，类型缓存持续膨胀；临时根控件反复套完整QSS；密集波形抗锯齿 | 复用ABI类型、真实Show时确定QSS所有者、仅波形轮廓关闭AA；首交互和连续p95另验 |
| 首屏未真正ready | GUI同步读工程/创建mpv，服务调度完成被误当结果完成 | 后台IO/mpv、分段GUI装载、六项真实阶段门，等PCM/V2/可见字幕/paint；错误带阶段与重试 |
| V2约200ms重播 | preroll→play/GUI迟到产生重复硬seek；暂停也被传作seek、seek token被清掉 | 显式Clock seek_generation贯穿，同代际跨pipe epoch拒绝PTS回退；暂停不创建seek |
| 偶发2×rapid帧回退/卡边界 | 同代际跨epoch缺少单调门；30fps整数333/367ms落在350ms半帧容差两侧 | 保留显式代际；半帧容差ceil为17ms，未跳过开头200ms |
| 4×音频断续 | Qt线程仍共享GUI Python锁；ring有料但物理设备回调迟到290–2299ms，扩大缓冲仍失败 | 单QAudioSink迁至隐藏进程，控制/遥测命名管道，独立写线程合并遥测，80ms缓冲；不另建主时钟 |
| 起播PCM短缺 | QIODevice内部预读绕过应用的暂停/代际门；processedUSecs又被重复扣native队列 | Unbuffered设备+代际发布门，设备时钟估计不二次扣队列 |
| 默认0dB成片不一致 | 只有gain映射非空才捕获audio_mix，默认回退原media_path | 所有工程共用serializable audio_graph，由preview/export分别编译 |
| G视频黑 | 全屏不透明scrim盖住native child；gain刷新触发视频重同步 | 不覆盖视频的对话框，临时gain仅影响音频，apply一次事务，cancel即时恢复 |
| Web持续帧慢 | 重建/写原始帧文件开销；暂停everyNthFrame=2继承进播放；Windows sleep(1ms)实为约15ms | mmap双缓冲仅ACK后复用、play恢复every1、actor成对申请1ms计时精度 |
| 暂停后54ms校正 | 本地请求锚点随后被mpv迟到heartbeat覆盖 | 锚点持有至下一个显式意图，源码/冻结偏移均0ms |

V1/mpv与`PlaybackClock.presentation_ms`仍为唯一呈现时钟；V2 ffmpeg是follower。音频进程拥有物理sink和解码混音，不独立决定播放时间。持久决策见[ADR-0013](../../adr/0013-shared-audio-contract-and-output-gain.md)、[ADR-0014](../../adr/0014-isolated-audio-endpoint.md)。

## 3. 登录与现有会话

官方路径固定为 `C:\Users\12\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe`，本机`login --help`已检查。无需依赖PATH上的codex.cmd。共享broker锁覆盖Home/Studio快速重入；取消/失败后重新读取官方status，已有可用会话保留READY，按钮为重新登录/切换账号。AGY保持无参数交互入口、隐藏后台models/session/request和已有High选择。

源码222146和r3冻结230548各23/23：10项模拟登录控制（已登录、未登录、取消、spawn失败、路径含空格、重入、AGY隐藏启动等）+13项已有provider功能。真实High schema请求24.020/12.400秒，Codex schema9.700/7.989秒；只发送固定Balatro设计JSON，不上传素材、源码或用户文件。High保存重开/模型刷新正常。

首次provider批次被自动审批以“未知出站载荷”拒绝；审阅并证明固定提示和用户授权后重审通过，没有绕过审批。未执行logout、凭据读取/复制/删除或真实重新登录。**用户需在新EXE内主动点官方登录/AGY登录，确认实际终端、浏览器OAuth、取消及无CMD闪窗**；模拟创建参数通过不能冒充真人认证链通过。

## 4. Studio加载与首次交互

单位毫秒，阶段值是相对点击进入Studio的累计完成时间，部分任务并行，不能相加。表中源码为223614、冻结为r3 230331；r3启用了加载页截图，包含截屏开销。

| 完成点 | 源码冷 | r3冻结冷 | 源码真实Home重开 | r3真实Home重开 |
|---|---:|---:|---:|---:|
| 读取工程 | 104.623 | 74.909 | 32.539 | 32.949 |
| 建立时间轴 | 573.377 | 603.944 | 219.053 | 253.805 |
| mpv进程创建 | 132.499 | 104.651 | 复用 | 复用 |
| 播放器/V2首屏可用 | 864.861 | 990.769 | 342.201 | 580.686 |
| 音频可用 | 955.041 | 1344.562 | 344.300 | 592.913 |
| 可见字幕结果 | 617.097 | 973.223 | 236.100 | 272.961 |
| 时间轴首paint | 624.992 | 655.197 | 243.402 | 279.375 |
| gate完成 | 957.790 | 1347.392 | 346.855 | 595.161 |
| Home关闭→重开总墙钟 | — | — | 430.136 | 644.826 |

无加载截图的r2冻结224846冷987.841ms、真实Home重开406.591ms；r2→r3只增加实际成片/加载图审计，不改产品逻辑。驻留同工程重入0ms另记hot，不当作真实关闭重开。源码MainWindow构造至第一次paint另为7761.356ms，不混称Studio冷启。GUI装载期间max为源码150.840ms、r3含截图299.806ms；首次交互门约束在遮罩消失后，不宣称整个加载过程无长帧。

波形/缩略图首屏调度源码5.305ms、冻结3.755ms，完整缓存后台继续；隐藏面板、AI provider不纳入gate。普通/Graph/Web分别用实际结果验收，六阶段没有用固定秒数推动百分比。加载错误为具体阶段并显示重试/返回，坏JSON重试后ready通过。r3名为`loading-error.png`的图实际已被立即重试切回读取工程，**该图无效，不能当失败页证据**。长测后独立源码坏JSON场景保持错误状态，确认“读取工程失败”、具体异常、重试/返回同时可见：[真实失败页](../../../tmp/studio-startup-audio/failure-surface/loading-error-visible.png)、[运行状态](../../../tmp/studio-startup-audio/failure-surface/result.json)。此Qt图仅证明加载UI。

| 遮罩消失后指标 | 源码 | r3冻结 | 目标 |
|---|---:|---:|---:|
| 首zoom最大GUI间隔 | 76.263 | 21.306 | ≤100 |
| 连续30zoom p95 | 11.010 | 10.564 | ≤16.7 |
| 首play最大，1× / 2× / 4× | 31.689 / 14.366 / 13.912 | 16.049 / 13.261 / 14.381 | 每项≤100 |
| 连续play p95，1× / 2× / 4× | 13.338 / 13.577 / 13.015 | 13.402 / 13.007 / 13.325 | 每项≤16.7 |

静态主题加载页已自身读图检查，Studio chrome不再运行全屏渐变动画；字幕主题的foil/渐变/机械动效保留。**100–150ms淡入尚未实现**：现在直接撤下原生子遮罩，没有以未经验证的native透明动画冒险覆盖视频；该项保留在活清单，不能称加载体验全部完成。

## 5. V2首秒PTS与PCM

源码223614及r3冻结230331 reliability各129/129。18组起播：V1-only/V2-only/both×1/2/4××0/seek2秒；18组间断：V2-only/both×1/2/4××cut/resume/rapid。各组记录Clock、显式seek代际、实际ffmpeg帧PTS/decoder_state、首PCM时间与chunk hash；未再看到同代际首秒重复区间或非单调回退。

六秒testsrc2视频与chirp/click合成素材完整输出：1×1,152,000字节，2×576,000，4×288,000；均48k stereo s16le、一个有效PCM代际。视频由逐帧PTS标识，未另烘焙可见帧号；首尾保留、首秒chunk hash唯一。倍率使用atempo保音调，非周期丢块/复播追时钟。V2是ffmpeg后端，因此保存PTS/pipe请求而不是虚构Qt positionChanged记录。末次源矩阵后又有真实ffmpeg半帧取整测试，最终冻结矩阵覆盖该取整代码。

失败223034的V2-only 2×rapid被保留：128/129而不是“基本通过”。修复后223614和冻结r3通过，r1未完成的构建被停止并保留目录。

## 6. 音频长测、实际成片与G

源码真实FLV 4×五分钟（215819）已完成：300.006488秒墙钟，57,618,048字节=300.094秒设备提交PCM（含native排队）；同一PCM代际、同一音频端点PID17012、33,748回调，首PCM24.228ms，最大回调25.687ms，末端源时钟差−76ms、underrun0。四组seek、三组热切倍率、故意持GUI Python锁700ms通过：1.801721秒墙钟期间仍提交1.904秒PCM。**此文件实际为13/13，不按先前进度口述写14项。**

最终r3真实FLV 1×1200秒墙钟（230806）完成13/13：1200.101764秒墙钟，230,431,488字节=1200.164秒设备PCM（含native队列），135,000回调、首PCM13.433ms、一个PCM代际[6]、一个source代际[3]、同一端点PID45880，欠载/解码错误均0。直接由PCM时间戳计算回调p95=10.537ms、max31.843ms（遥测max31.762ms）。四组seek和4→2→1热切后均Active/NoError、端点不重建；GUI锁700ms压力期间1.807573秒墙钟提交1.914秒PCM。

**同步精度并非全部关闭**：连续12,001条样本的requested-source drift范围−204…+29ms，绝对值p95=174ms，最后−186ms；约第10分钟起形成负偏差平台。该值是Clock/设备观察量，不是实测声画扫描差。长测自动checks未设置严格A/V漂移阈值，因此13/13不能冒充同步完全达标；需后续区分主呈现时钟、观察延迟和物理输出。设备PCM SHA256=`0dac8a51a1305321162dae04f160b688f8d9a9ab879f93719109765f45c8d2c8`。[完整结果](../../../tmp/theme-track-playback/frozen-/20260908-230806/endurance-acceptance.json)、[紧凑统计](../../../tmp/theme-track-playback/frozen-/20260908-230806/endurance-summary.json)。

音频输出是Fosi Audio MC351。源码实际WASAPI整设备录音324.7秒，分析初始offset1400.667ms、最弱有限相关窗口0.004863，多处输出静音导致NaN相关，且捕获有discontinuity警告。这个失败样本**不能证明设备实录与本应用PCM完整对应**，也不能从它直接归因应用断音；系统混音、音量/路由、采集均需分离。

最终r3实际WASAPI录音1222.5秒完整落盘。按提交PCM对齐，初始offset258.667ms；连续20分钟每5秒取1秒，共240/240个有效相关窗，最低相关系数0.989897，局部对齐修正均−0.041667ms，没有观察到采样窗口中的重复/丢段漂移。这是整设备实录对应证据，仍不等于逐样本全部通过或真人听感。23:20只读检查主设备音量1%、EXE会话5%、未静音且有信号；系统eMultimedia默认指向另一设备，实际Qt及录音均为Fosi。未改用户音量。

为分离低音量16位量化，长测中另取6秒浮点WASAPI，按两边QPC时间戳定位同期PCM：全6秒相关0.999999846，逐秒最低0.999999718，RMS比0.034981，接近Qt70%×会话5%；无整段零样本。不能据此推断旧源码录音失败的确切原因。[20分钟实录分析](../../../tmp/theme-track-playback/frozen-/20260908-230806/loopback-analysis-v2.json)、[浮点分析](../../../tmp/theme-track-playback/frozen-/20260908-230806/float-loopback-analysis.json)、[浮点实录](../../../tmp/theme-track-playback/frozen-/20260908-230806/wasapi-float-sample.wav)。人工外放听感gate保留。

共享图包含V1/V2/A1/A2 source/asset/clip身份、轨序、默认0dB、正负gain、mute/solo、linked trim、播放/导出范围；速率仅在preview transport。源码225641与r3冻结230451各27/27。真实成片−12dB频率幅度比0.250269（预期0.251189，AAC编码口径）；以下额外五种范围MKV均与预览编译PCM比较，各48,000标量样本、0.5秒：

| 实际成片图 | 相关系数 | 成片/预览RMS比 |
|---|---:|---:|
| default 0dB | 0.999999993 | 0.999979062 |
| +6dB A1 / −12dB A2 | 0.999999996 | 0.999980321 |
| mute A1 | 0.999999989 | 0.999981381 |
| solo A2 | 0.999999979 | 0.999982132 |
| linked trim | 0.999999993 | 0.999979062 |

G播放/暂停共30轮源码与冻结原生mpv图、WinId/Hide/Show/代际/事务检查通过；视频native帧持续更新，gain不重建视频或sink。普通拖24px=+6dB，Shift同距离=+1.5dB，Ctrl12px=+15dB，范围−60…+24clamp；真实Qt鼠标修饰键/键盘−12.5输入/方向键测试5项通过。拖动只改试听映射，应用一次undo，取消/Esc恢复打开前值，0dB重置保留。

源码有效前台证据：[暂停G](../../../tmp/theme-track-playback/headed-/20260908-215331/gain-False-desktop.png)、[播放G](../../../tmp/theme-track-playback/headed-/20260908-215331/gain-True-desktop.png)。后者人工查看等待到EOF但末帧保留，初始播放另有native图。冻结native图有效；冻结桌面裁剪被其他应用遮挡，不作为前台证明。Windows捕获两次`SetIsBorderRequired`不支持、冻结激活工具报`foreground window did not report a process id`，故**冻结前台DWM证据仍缺**。不以Qt grab代替native证据，也不据此关闭KI-23整窗单帧闪黑。

## 7. Web与暂停before/after

原生mpv上传ACK间隔（不是GUI镜像/页面API/扫描fps）：

| 样本 | 1× p95 ms | 2× p95 ms | 30操作max ms | 结论 |
|---|---:|---:|---:|---|
| 本轮基线204739 | 57.66 | 77.11 | — | 未达40 |
| mmap单独205158 | 76.87 | 55.48 | — | 写入改善但仍失败 |
| 采样模式205724 | 36.58 | 43.91 | — | 2×仍失败 |
| actor计时211412 | 36.10 | 32.73 | 303 | 帧间隔过门，操作未达 |
| 最终源码222535 | 30.056 | 28.890 | 241.410 | 本样本两门通过 |
| r2冻结225310 | 28.043 | 28.995 | 235.812 | 本样本两门通过 |
| 最终r3冻结230524 | 28.134 | 29.137 | 254.140 | 帧门通过，操作略超250 |

最终源码/r3冷首真正Web帧995.355/1623.515ms；暖1×54.412/47.787ms、暖2×122.646/25.698ms。这些是首次渲染结果延迟，不当作GUI长帧。每倍率短稳态约1.7秒、约90原生ACK样本，30操作含暂停/seek/恢复/改文案等；不推广为20分钟持续Web或显示器实际fps。动画未静态化，未做未经数据支持的GPU重构。

| 阶段 | 源码p95/max ms | r3冻结p95/max ms |
|---|---:|---:|
| CDP队列 | 10.177 / 23.806 | 4.840 / 11.911 |
| PNG解码 | 10.113 / 13.038 | 10.144 / 11.358 |
| crop/copy | 4.729 / 7.212 | 4.679 / 7.666 |
| mmap写入 | 6.583 / 14.212 | 6.650 / 8.156 |
| 上传ACK延迟 | 11.946 / 24.128 | 13.455 / 64.009 |

基线原始write最大243.26ms，mmap后单独样本10.50ms，但仅这一步不能解决全部帧率；Windows sleep(1ms)实测中位15.22→1.06ms解释actor阶段。队列按单在途+最新帧合并，不积累过期请求。KI-25的40ms短稳态门达成，冻结254.140ms长尾保留。KI-26由54ms后校正到最终源码/冻结pause_delta=0ms，原失败样本仍存。

## 8. 回归、失败样本、提交和剩余顺序

| 场景 | 源码目录（headed-） | r3冻结目录（frozen-） | 结果 |
|---|---|---|---|
| reliability | 20260908-223614 | 20260908-230331 | 各129/129 |
| feedback/实际音频图 | 20260908-225641 | 20260908-230451 | 各27/27 |
| providers | 20260908-222146 | 20260908-230548 | 各23/23 |
| live-edit/阴影 | 20260908-222323 | 20260908-230631 | 各102/102 |
| Web功能 | 20260908-222535 | 20260908-230524 | 各9/9，数值另见上表 |
| endurance | 20260908-215819（4×300秒） | 20260908-230806（1×1200秒） | 各13/13，A/V偏差单列 |

根目录均为 `tmp/theme-track-playback/`。上一轮时间轴拖拽、阴影和Balatro仅回归，未重做视觉。源码单测：核心50通过（critical-final-tests-r3.log）；真实ffmpeg/Clock/native14通过；G修饰键5通过；音频进程/主题/登录58通过；真实导出补充8通过。测试集合有重叠，不能相加称唯一测试总数。

正式`run_tests.bat`已运行：compile/compileall门通过，pytest到3%显示两项失败后长期无进展，90.255秒结束所属进程树，未跑完整仓。p68经`git archive`基线副本对照：基线和当前均17通过、相同5失败，且打印后native退出−1073740791；失败为transform_mouse_drag、analysis_purpose、ai_preview_centered、ai_preview_real_motion、ai_recipe_semantic_richness_retry。未将这些称新回归或本轮全绿。release-hygiene仍3个旧问题：保护备份内ShortcutIdentity.exe、保护备份旧round46私人路径、当前旧round46私人路径；未改保护备份/无关旧脚本。

本轮失败样本保留于tmp，以下只列用于推翻假设的关键样本，非删除其余日志：

| 时间/目录 | 失败/限制 | 后续证据 |
|---|---|---|
| 203026/203940 | PCM短缺 | Unbuffered+发布门后完整六秒 |
| 204511 | 1× GUI p95 16.79ms略超 | native消息/波形后最终≤13.6ms |
| 204739/205158/205724/211412 | Web每步仍有未达门项 | 最终40ms通过、r3操作254ms仍保留 |
| 205947 | loopback有discontinuity/低相关；热切漂移 | 共同起始锚点+端点隔离，听感仍未代签 |
| 210225 | 首次300秒尝试仅9.45秒PCM/10.3秒实录，native失败 | 增加checkpoint，否定“仍是六秒工程”猜测 |
| 212215 | 300.10秒只提交298.31秒、callback290ms、漂移7255ms | 不以underrun0掩盖物理回调断续 |
| 212920 | 320ms缓冲30秒改善，不能代表五分钟 | 继续长测 |
| 214318 | 320ms仍callback585→2299ms、漂移约31.5秒 | 改独立音频进程后215819通过 |
| 多次首zoom150–194ms | cProfile不足以覆盖native回调，额外render反而+245ms | 撤掉额外等待，py-spy定位MSG类型缓存 |
| 222615 | 连续zoom p95 23.761ms | 波形轮廓AA限定优化后约11ms |
| 223034 | 128/129，V2-only2×rapid PTS非单调 | 显式seek token+跨epoch单调门 |
| 224116 | 冻结激活工具失败，人工标记等待导致timeout | 224846及r3正常固定矩阵通过；前台证据仍不足 |
| r3 loading-error图 | 延迟截图时已进入retry | 不作失败页证据，需独立保持错误状态截图 |
| 浮点辅助采样前两次 | tmp/inspect.py遮蔽标准库；误以为PCM边录边落盘 | 临时helper隔离sys.path，先记浮点与QPC、长测后对齐；未改产品 |
| p68/正式入口/hygiene | 存量失败或超时 | 如实保留，不称整仓发布通过 |

逻辑提交（基线之后，按执行顺序）：

1. `4e3434c` Codex/AGY登录进程与状态。
2. `bc827d9` V2起播代际/PTS。
3. `ee4f6b9` 真实readiness。
4. `f4f6989` 共享音频图/PCM。
5. `f76208e` G视频与拖动/取消。
6. `ec72964` Web/暂停锚点。
7. `43025ca` mpv后台创建与登录回归。
8. `a978721` WASAPI端点独立进程。
9. `fc8d53d` 控件Show时主题所有权。
10. `be7351b` native消息/波形/异步心跳性能。
11. `43070ab` 审计与Build Truth。
12. `761b0de` 暂停seek token与整数半帧。
13. `ad3dc5c` 冻结实际音频图成片/加载图审计。

下一顺序：先新EXE真人OAuth/扬声器试听，追踪长录播−186ms观察偏差并补冻结前台G/DWM证据；随后处理Web操作长尾、真正应用冷启/载入淡入与KI-23单帧复现；再进入P1波形LOD、完整恢复矩阵、五主题语义组件及旧发布卫生。已完成的数值/功能门与这些未关闭项分开，不宣称所有P0或全仓发布已完成。剩余项在[活计划](../../exec-plans/active/2026-09-studio-reliability-remaining-gates.md)逐条跟踪。
