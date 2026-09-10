# 2026-09-10 真人反馈：渐进缩略图、V2跟手性与字幕设计重建

## Goal
从运行提交2b7648b（接手HEAD511ec40）继续，按真人反馈修复冷缩略图首显/轨道公平性，测量并改善真实V2素材4×呈现节奏与Clock追赶，重建有原skills依据、单一动画时间系统的AI字幕流程及全新北极熊样例。

## Non-goals
不改ASR、工程/settings schema或用户数据；不复用失败主题的熊SVG/构图/动作；不进行长噪音测试，不用旧自动评分或诊断素材FPS代替真人反馈。

## Acceptance criteria
1. 冷缓存各可见clip首帧目标300–500ms，视口80%约2s、100%尽量5s，热缓存约200ms；保留未达标实测。占位即时，可见请求按实际格数、V1/V2公平，pan/zoom代际取消，播放暂停后台补齐。
2. 实际V2素材ffprobe编码/帧率/GOP/PTS信息；15–20s短测记录逐秒真实画面更新、帧间隔、最长重复、Clock/两轨PTS误差及play/seek恢复。稳定约30fps或有明显改善及真实瓶颈；1×与音频不回归。
3. 生成前完整阅读指定skills与必要引用，写六点失败审计；DESIGN.md先行、三份不同静态英雄帧、字体实屏比较，Grok4.6选定方向实现，最多三轮截图定向修复。
4. 单一权威动画时间系统，确定性seek/结束清除/短cue阅读；浏览器、Studio、HTML及真实导出一致。审美逐项检查，不能用总分掩盖失败或冒称真人认可。
5. 以上通过才构建独立新包；Build Truth、路径/大小/SHA256、源码提交和未完成项可核查。

## Current state
缩略图里程碑106a833、真实V2优化fb06f06已提交；共享主题运行时493ca26与第三轮视觉样例已验证，播放均匀性及原生编辑框边界仍未关闭。首次接手仅既有未跟踪dist-prev-8f242df-prebuild/，保留。附带theme.html确为雪绒刹停失败样本（YaHei、左熊右字、CSS keyframes与三个infinite）；未发现独立theme(1).html，使用用户本次明确附带文件。此前自动7–9分已被真人否决，作废。未构建新包。

## Tasks
- [x] 完整指定skills/必要引用、失败主题实屏审计，确定运行时与必要规则。
- [x] 渐进filmstrip调度与独立冷/热/交互短测；最终整应用交叉验收随播放一起进行。
- [x] 真实素材profile、基线、改善与对照短测；帧间隔门未完全通过，见实测。
- [x] DESIGN/字体/三英雄帧，Grok样例与确定性运行时/生成门（助手实图检查，不是用户认可）。
- [x] 浏览器/Studio/实际导出外观与位置一致性及相关回归；原生编辑框轮廓另列未完成。
- [ ] 逐门核验、分块commit、文档/ADR、满足条件后独立构建。

## Verification strategy
所有新工程/配置/缓存/日志/截图写tmp/progressive-v2-theme/；正式缓存和用户工程只读。单次缩略图≤15s，播放15–20s、每组≤3min；静音测试素材。实屏去重与解码/ACK计数分开，记录测量器开销；不把内部PCM当真人听感。GPT自身查看截图，不使用agy评审。Grok只发送设计所需的brief/字幕/必要裁切截图，沿项目既有授权通道，凭据不读取。

## Findings
- 旧验收仅覆盖热缓存231命中及功能门，不能证明各轨冷首显时限。
- 旧4×诊断实测V2约40fps，但Clock中位滞后约455媒体ms；真实工程和逐秒节奏需重新测量。
- 旧HTML正文的CSS动画由WAAPI适配器scrub；不符合用户本轮指定HyperFrames/Remotion原规范，不能继续称两框架综合设计。

## Decisions
- 用户最新要求覆盖旧plan中的长测、审美分数和旧生成规范；以本计划为本轮验收依据。
- 完成原skills审计前不请求Grok生成HTML。
- 新主题选HyperFrames/GSAP为唯一权威动画运行时。统一MotionSpec编译为paused timeline，Studio/HTML/Remotion共同seek；Remotion仅最终合成与编码。旧CSS主题仅兼容读取。

## 原skills与失败样本审计（生成前）
1. **原规范实质**：完整读取项目subtitle-theme-aesthetics、agy-visual-review；全局HyperFrames入口；官方HyperFrames SKILL、captions、typography、motion-principles、dynamic-techniques、house-style、css-patterns、GSAP SKILL；官方Remotion best-practices、captions、display-captions、markup、interactivity。路径在`.agents/skills`、`C:/Users/12/.agents/skills/hyperframes`、`C:/Users/12/.codex/plugins/cache/openai-curated-remote/hyperframes/0.1.2/skills`及`remotion/1.0.7/skills`。要求视觉身份/英雄帧先行、字体角色、阅读时间、确定性动画与硬清场。未找到名为2byteskill的原目录；用户允许自行整理，新建项目skill并注明非原件。
2. **实现遗漏**：theme_art_direction_v2把三方向限制为三个本地构图、直接指定YaHei，C阶段仍允许CSS keyframes，十项7分仍被当作终点。studio_ai旧契约鼓励infinite与强制物件数；WAAPI scrub不等于HyperFrames/Remotion规范。缺真实字形比较、DESIGN和静态英雄帧到动画的门。
3. **失败HTML**：127.0.0.1浏览器已在真实游戏背景查看120/1500/2850ms。稳定画面为行首小熊+普通粗白字，雪痕/熊未进入字形整体轮廓；入场先露无信息小熊，三类无限环境动作不服务阅读，出场只是平移/褪色。原文包含重复wt-stage/wt-cue、YaHei主字体、keyframes、三个infinite。首次iframe自动播放与seek竞态产生空帧，显式点击稳定按钮后正确复现；空帧不算主题英雄帧。旧7–9分作废。
4. **HyperFrames适用**：离线HTML英雄帧、有限GSAP编排、paused注册、前后seek、结束清除、CLI布局/对比/动画地图。整屏广告的满画面/元素数量/环境运动不适用于透明字幕，默认卡拉OK不覆盖用户禁止逐字套路。
5. **Remotion适用**：字幕时间编排与视频导出，frame/fps向共享runtime提供时间，渲染屏障等待字体/seek；保持placement交互结构。如未来明确选纯Remotion则整套React组件同源，不双写动作。
6. **权威理由**：本项目主题主要交付是HTML，Studio消费者为浏览器，统一paused GSAP最直接。用结构化MotionSpec而非开放模型任意JS，保留安全边界。Remotion只寻址同一主题并承载导出。离线字体须真实打包，不能假设2Byte编译器已有HyperFrames字体嵌入能力。

冲突裁决：本轮用户要求高于旧agy通路、厚描边、环境循环和卡拉OK默认值；使用GPT自身视觉逐项判定，无评分平均放行。

## Blockers
无外部授权阻塞；本轮未通过的工程门是V2逐秒节奏均匀性。新发现Web主题的橙色交互框仍沿用Qt代理文字边界，真实像素与框错位；数据变换和导出位置一致不覆盖这个视觉缺陷。12门未全绿，不构建新EXE，不将计划移入completed。

## Progress
- 13:38共享运行时：新主题20项实采全部通过，修复延迟FROM之前先露完成态再跳回的真实视觉bug；六张生产Remotion帧一致，实际90帧ProRes4444共21,055,633字节，六张解码帧可见区MAE 0.214/0.219/0.218/0.218/0.205/0.763。此为第三轮视觉修订前的技术证据，不能冒充最终视觉通过。
- 真实Studio保存位置验收131706共15/15：三处拖动、play/seek/undo/redo/保存/重开/HTML一致；保存工程再走AdvancedRendererBackend实际3秒导出，LIVE/编码overlay包围框同为[296,161,662,257]，MP4 1,263,231字节。第三轮视觉稿之后需更新最终主题证据。
- 最新76项回归通过（53项主题/编译/双轨/短收口，23项Qt面板/mpv/原生缓冲）；tsc --noEmit通过。新CLI检查layout7采样、motion61采样、runtime/lint均零错，但contrast checked=0；keyframes静态解析不能展开通用外部编译器，空tween和--shot未选中均保留为限制，不能宣称通过。实际MotionMap七动作、单paused timeline和关键帧由生产runtime实采。
- Astra浏览器亲看最终技术稿100/200/1500/2850ms与游戏/浅/深底：深底和游戏可读，浅底#F0E8DA文字过淡，熊仍有扁长鼻标志感。判定浅底关键失败，13:33发出第三轮Grok定向修订（只改善轮廓/浅底可读性，MotionSpec不变）；未用平均分放行。
- 新诊断actor排队/IPC ACK分开记录。131809限30Hz降到21.28fps已撤回；其actor队列P50/P95/max=0.15/19.21/151.98ms，IPC=6.69/27.44/79.88ms，写盘=0.47/0.79/21.97ms。132239 GIL改1ms为33.48fps，但GUI Clock P95升532.30ms、seek145.16ms，已撤回。133032停止两类字幕预取33.68fps、P95间隔66.67ms、GUI Clock P95 348.01ms、seek135.10ms，仍不均匀，仅确认预取是部分负担，不以删功能冒充修复，已撤回。剩余主链是GUI字幕切换/快照与独立解码→CPU位图→mpv发布的排队抖动，普通NVDEC吞吐不是唯一瓶颈。
- 全流只读校验：V1 10939帧、V2 10006帧，均无缺失/倒退PTS，无偏离60fps间隔的帧；V1 GOP恒0.5s，V2 0.8833–2.5s（含场景切点）。两份静音副本与原片视频包SHA256完全一致；原文件SHA与初始基线待最终复核，数据在media-font-evidence.json。
- 真实字体样张font-comparison.png：得意黑、快乐体、黄油体、优设标题黑、猫啃什锦黑、雅黑同句同84px无描边。选得意黑作为主表现字体；前三种OFL原字库入离线资产，思源黑体完整字库转换WOFF2作回退，模型不得注入外部URL。
- 第二轮“雪坡探看”静态修订已亲眼查看：圆耳/厚掌修正第一轮狼状尖耳，三段薄刮痕替代直蓝下划线；保留原生斜字与句尾接触。已进入Grok动作编排，仍非最终动画/用户认可。截图反馈传输曾因模型调用禁用image_edit失败，后续按Astra实图文字结论实施；未冒称Grok读图成功。
- 新生成流程落实DESIGN先行、三个实际HTML英雄帧、显式选定后MotionSpec，移除新方向自动分数。未完成静态帧可单独重试；54项新旧主题/身份/编译/安全/mpv回归和2项真实Qt面板fixture通过。技术fixture的HyperFrames lint无错误；首次check误将未加引号的逗号参数只采0.1s，虽motion有61采样，不能当完整布局/对比通过；最终稿需正确重跑。
- 130427跟随选行实验32.19fps，P95间隔66.67ms、P99 151ms；无明确收益已撤回。130941视频发布升优先级实验32.17fps，亦撤回；原始失败/实验证据保留。继续拆分actor排队/IPC回执耗时，不将未改善实验算作优化。
- 真实V2基线115808：20秒播放/8秒处seek90s，WGC原游戏像素匹配源帧，原始去重27.822fps；逐秒36/46/35/34/23/36/34/46/43/34/18/16/22/16/39/16/22/0。GUI同tick观察Clock偏差中位-87.38ms、绝对P95 587.63ms；真实原生首次当前帧play32.57ms/seek190.04ms。指标不使用ACK次数冒充屏幕FPS。
- Profile定位：每源帧VideoFrame.reformat新建全核SwsContext导致转换尖峰；复用2线程VideoReformatter后600帧微基准CPU1314/NVDEC1049源fps，CUDA只下载选中显示帧。真实CUDA探帧失败则CPU fallback，D3D11VA实测不可用未采用。16原生帧有界前瞻，过期帧在转换前丢弃。PlaybackClock收到锚点最多外推500ms，暂停/seek撤销。GUI延后刷新重新取当前Clock，避免旧值带新时间戳。
- 原生字幕全图RGBA同步写盘与视频共用锁约16ms/次；新增后台裁切与独立双缓冲、可撤销epoch，ACK前不覆盖或关闭。GUI selectedRows改为单行selection查询。后续profile GUI累计11.2→7.7秒/20秒，仍有快照构建/预取/选行与到帧轮询负担，未宣称彻底无抖动。
- 121649阶段32帧附近改善：31.413fps，GUI Clock P95 324ms，但不同短测有波动。122834缩略图关31.173fps，说明主要瓶颈不再是后台缩略图；1×122712原始内容更新24.454fps，GUI Clock P95 37.57ms，underrun0/sink NoError。
- 发现seek边界同generation跨decode epoch旧帧可进入合成，121649原始证据保留（90000ms请求收到32883ms旧帧）。合成器增加decode_epoch，输入seek立即撤销待发布视频位图；123450之后未再出现该跨时代旧帧。
- 124323单个不变换V2改由mpv GPU缩放原解码图，免QPainter二次整图采样。真实WGC32.519fps，逐秒45/50/34/34/36/42/48/49/50/38/21/19/31/20/44/16/28/0；间隔P50/P90/P95/P99=16.67/33.33/66.67/166.17ms。GUI Clock中位-69/P95 439.64ms；原生发布需求锚点偏差中位-2/P95 393.2ms；V2减原生V1观察值中位-116.33/P95 401.33ms。play70.76ms/seek106.23ms。**仍不能称所有秒稳定30fps**；原源片130–136s近静止，原始最长重复1804.53ms包含素材静止，保留不扣除。源图像57.46%相邻帧变化低于阈值，必须同时解释画面内容与解码节奏。
- 新主题：Grok三份DESIGN在HTML之前保存，实际1920×1080得意黑/快乐体/黄油体英雄帧已渲染；Astra全部拒收（耳点漂浮、无法识熊、棕色掌印贴字）。改“雪坡探看”新DESIGN做第一轮修订；带裁切图600秒阶段超时，重试触发被禁image_edit而失败，保留原流，未放开工具权限。当前以Astra实际图像结论继续同一阶段，不冒称Grok看图成功。
- 共享GSAP MotionSpec初验124159：首次t=0与倒退t=0修正后19项通过，含5个反向seek、单paused timeline、无CSS动画、无脚本错误、结束全透明、100/300/500ms至少65%阅读、6个生产Remotion与LIVE帧MAE<2。此为技术fixture，非最终主题验收。
- 114507已就绪UI冷开真实工程：V1首83.37ms、50/80/100%=573.90/881.52/1057.12ms；V2首122.58ms、50/80/100%=573.90/824.47/1030.83ms。全44格，前台生成44、2容器、44源关键帧。114726热开44磁盘命中，首69.25ms、50/80/100%=99.52/128.51/158.64ms；随后5秒起的精修不计启动必需生成数量。
- 115450快速zoom/pan/回原视口（14.9秒观察）：初始冷V1首104.55ms/50%=839.27/80%=1263.50/100%=1510.70；V2首154.34/803.84/1166.40/1476.99ms。代际前台数量1→5分别44/2/44/44/0，离开视口后无旧代际交付，回全景全复用；7–10秒模拟播放暂停时decoded始终134。共134前台+18空闲精修，错误0。前六调度为V1首、V2首、V1中88s、V2中80s、V1尾176s、V2尾160s，再交替填格。结果及原图在tmp/progressive-v2-theme/filmstrip。
- QTA隔离配置首次12套图标字体安装耗约1.3秒，真实全窗首次paint约1.4–1.5秒；与已就绪窗口打开媒体分开报告。新2byteskill通过官方quick_validate（UTF-8模式），不复写其他历史skills。
- 已读取完整用户接手正文、附图、失败HTML、最新状态/验收、ADR0018/0019及验证约定；正在追查原skills与当前代码。
- 从已有隔离工程定位V1未眠野.mp4、V2[NOTBAD]未眠野前段7.mp4；均1080p60 H264 Main，V2带B帧、V1不带。只读ffprobe及12s帧样本在tmp/progressive-v2-theme。
- 113711冷基线：15s内未达50%，V1/V2约1616ms首显；44可见格却wanted259/decoded69。113925首改：wanted44/decoded44、2持久容器公平轮询；解码首186/222ms，真实paint首1406ms即全44格。首次Qt绘制1378ms需另查，未声称500ms首显已通过。

## 本轮最终验收账本

### 打包门逐条核对

| 门 | 状态 | 实证与限制 |
| --- | --- | --- |
| 1 当前视口首张快 | 通过（已就绪UI开媒体） | V1 83.37ms，V2 122.58ms；整应用首次图标字体初始化另计约1.3s |
| 2 V1/V2不长期空白 | 通过 | 44格全显，公平轮询；真实Studio短测亦全显 |
| 3 不先生成不可见全秒图 | 通过 | 首轮需求44/前台生成44，非259；后台空闲精修与首轮分开 |
| 4 真实V2 4×改善并定位 | 通过改善分支 | 原始画面27.822→32.519fps（+16.9%），未宣称每秒30；源解码快而GUI/位图发布仍抖 |
| 5 帧间隔均匀、快速追上 | **未完全通过** | play/seek首当前原生上传71/106ms；间隔P95 66.67/P99 166.17ms，仍有逐秒起伏 |
| 6 音频不回归 | 短测未见回归 | 1×原始内容更新24.45→24.56；所有静音短测underrun0/NoError；不冒称真人听感 |
| 7 新主题不沿用失败构图 | 助手实图通过 | 字行雪坡+句尾探身，得意黑；初三案全拒，再三轮定向修订，无旧SVG |
| 8 单一时间系统 | 通过 | 同一个7动作paused GSAP timeline；HTML/LIVE/Remotion同编译器 |
| 9 原skills实际规范 | 运行规范通过，CLI限制保留 | DESIGN先于HTML、英雄帧/字体比较、有限三阶段、短cue>=65%；静态keyframes无法展开外部编译器 |
| 10 浏览器亲眼查看 | 通过 | 127.0.0.1最终100/200/1500/2850/2970/3000ms，浅/深/游戏背景；未宣称用户认可 |
| 11 Studio/HTML/视频外观 | 外观和位置通过；编辑框另有缺陷 | 15项真实Studio控件；最终保存工程生产导出LIVE/overlay包围框同为[296,164,662,257]；橙色代理框未贴合实际字形，未覆盖为通过 |
| 12 无长噪音与意外窗口 | 本轮未见异常 | 15–20s静音性能场景，主题3s静音导出；只显式打开验收Studio/本地浏览器，无持续噪音 |

**本轮新EXE路径/大小/SHA256：无，未构建。** 不把旧r2当新包，不以10项通过平均覆盖第5门。旧文件与用户原片保留，V1/V2最终SHA与本轮初始值完全一致。

### 冷热缩略图

| 组/轨 | 首张ms | 50%ms | 80%ms | 100%ms |
| --- | ---: | ---: | ---: | ---: |
| 冷 V1 | 83.37 | 573.90 | 881.52 | 1057.12 |
| 冷 V2 | 122.58 | 573.90 | 824.47 | 1030.83 |
| 热 V1/V2 | 69.25 | 99.52 | 128.51 | 158.64 |

当前屏幕44格只发44前台请求，热缓存44命中、前台解码0。前六个为V1@0、V2@0、V1@88s、V2@80s、V1@176s、V2@160s，然后按轨轮询填格。14.9s pan/zoom组134前台/18空闲精修，播放暂停期间解码计数134不增长；无旧代际跨进新视口交付。

### 真实素材及可见播放

V1：1080p H264 Main 60 CFR，182.316667s，无B帧，GOP0.5s，tb1/60000，AAC48k。V2：1080p H264 Main 60 CFR，166.766667s视频/166.812s音频，有B帧，GOP0.883333–2.5s，tb1/15360，AAC44.1k。全流10939/10006帧，缺失/倒退PTS均0，所有帧间隔为1/60，无VFR证据；静音副本视频包SHA与原片完全一致。

| 指标 | 基线115808 | 最终生产实现124323 |
| --- | ---: | ---: |
| WGC原始像素匹配更新fps | 27.822 | 32.519 |
| 间隔P50/P90/P95/P99 ms | 16.67/50/100/181 | 16.67/33.33/66.67/166.17 |
| 最长原始重复ms | 1729.97 | 1804.53 |
| GUI观察V2−Clock中位/绝对P95 ms | -87.38/587.63 | -69.00/439.64 |
| 原生发布PTS−需求锚点中位/绝对P95 ms | -21/405 | -2/393.2 |
| play/seek首次当前原生上传ms | 32.57/190.04 | 70.76/106.23 |

逐秒基线：36/46/35/34/23/36/34/46/43/34/18/16/22/16/39/16/22/0。
逐秒改善：45/50/34/34/36/42/48/49/50/38/21/19/31/20/44/16/28/0。

每次20秒，中途seek90s；分析窗口去掉开始1秒与结尾0.5秒。原片130–136s有近静止画面，源相邻帧57.46%变化低于去重阈值，因此保留原始最长重复，不扣除静止、不把ACK算屏幕帧。WGC开始时刻非精准wall-clock同步，PTS误差单列同GUI tick与原生发布需求锚点两种口径，二者都不是精确屏幕scanout误差。最终V2−原生V1观察中位-116.33ms、绝对P95 401.33ms。关闭缩略图122834为31.17fps，说明后台缩略图已不是主要瓶颈。GUI profile仍有快照验证/预取/选行；IPC队列与纹理发布有尖峰，不承诺固定30fps。

### 最终视觉与导出

最终稿为Grok4.6第三轮，340.4s返回，MotionSpec与上一稿逐项相同，只修正字边/熊图形。Astra实际浅底876px浏览器复核可读；深底/原游戏/六关键帧、长句两行和原生Studio及成片均已亲眼查看。未用模型分数或总分平均放行。熊在极小预览仍是简化图形，用户是否喜欢尚未验证。

最终22项runtime全通过；6张生产Remotion帧及6张实际ProRes4444解码帧通过（可见区MAE0.103/0.111/0.110/0.110/0.089/0.693）。实际90帧透明MOV20,434,039字节，SHA256 1ebcf108a003e4a586f672f7e8cbaf37b1fa539e8e4960de9fdb044f4f0f2a06。最终实际Studio控件15/15，保存工程的生产后端3秒成片1,256,099字节，非只renderStill。

最终HyperFrames check：lint/runtime/layout/motion零错，7个布局时点、61个运动采样；contrast checked=0。静态keyframes/shot不能识别通用外部编译器，限制保留；生产runtime七动作地图与实采关键帧补充，未伪造一套CLI专用动画。

证据根目录：`tmp/progressive-v2-theme/`。`final-proof/game-1500.png`为英雄帧；`final-proof/keyframes.png`六关键帧；`final-proof/light-1500.png`/`dark-1500.png`；`font-comparison.png`真实六字体；`heroes/`保存初始三案及各修订；`motion-runtime/snow-slope-look-final/`保存HTML、JSON、22项结果、真实MOV与无声游戏MP4。`delivery/雪坡探看.2byte-theme/`为生产导出函数写入并重读的可导入档案，字体许可证附带；`delivery-manifest.json`记录路径/大小/SHA。最终Studio证据在`tmp/visible-playback-v2/runs/20260910-134044-1x-none-none/`。

### 提交与入口

- 106a833：`video_filmstrip.py`、实际视口调度与冷/热/交互验证、新2byteskill。
- fb06f06：`video_decode_worker.py`、`video_composition_worker.py`、`subtitle_raster_publisher.py`、`studio_video_canvas.py`、真实WGC测量；NVDEC/复用转换/后台发布/epoch撤销/GPU直缩放。
- 493ca26：`web_theme_compiler.py`/`theme_art_direction_v2.py`/`studio_theme_draft.py`实现DESIGN与实际英雄帧；`theme_motion.py`/`webThemeMotion.js`/`WebThemeSubtitle.tsx`/`live_web_preview.py`共用时间系统；可信离线字体、验证脚本、ADR0020、2byteskill规范。
- 本次样例源码在`examples/web-themes/snow-slope-look/`，提交身份见当前git log；未构建新EXE。

尚未完成：V2逐秒节奏；Web主题编辑框实际边界；用户审美认可；12门全通过后的独立冻结/Build Truth。计划保持active。
