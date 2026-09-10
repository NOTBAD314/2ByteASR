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
开始接手。工作区仅既有未跟踪dist-prev-8f242df-prebuild/，保留。附带theme.html确为雪绒刹停失败样本（YaHei、左熊右字、CSS keyframes与三个infinite）；未发现独立theme(1).html，使用用户本次明确附带文件。此前自动7–9分已被真人否决，作废。

## Tasks
- [x] 完整指定skills/必要引用、失败主题实屏审计，确定运行时与必要规则。
- [x] 渐进filmstrip调度与独立冷/热/交互短测；最终整应用交叉验收随播放一起进行。
- [ ] 真实素材profile、基线、改善与对照短测。
- [ ] DESIGN/字体/三英雄帧，Grok样例与确定性运行时/生成门。
- [ ] 浏览器/Studio/实际导出一致性及相关回归。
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
暂无；真实素材路径将从已有验收副本/媒体元数据定位，不改用户工程。

## Progress
- 114507已就绪UI冷开真实工程：V1首83.37ms、50/80/100%=573.90/881.52/1057.12ms；V2首122.58ms、50/80/100%=573.90/824.47/1030.83ms。全44格，前台生成44、2容器、44源关键帧。114726热开44磁盘命中，首69.25ms、50/80/100%=99.52/128.51/158.64ms；随后5秒起的精修不计启动必需生成数量。
- 115450快速zoom/pan/回原视口（14.9秒观察）：初始冷V1首104.55ms/50%=839.27/80%=1263.50/100%=1510.70；V2首154.34/803.84/1166.40/1476.99ms。代际前台数量1→5分别44/2/44/44/0，离开视口后无旧代际交付，回全景全复用；7–10秒模拟播放暂停时decoded始终134。共134前台+18空闲精修，错误0。前六调度为V1首、V2首、V1中88s、V2中80s、V1尾176s、V2尾160s，再交替填格。结果及原图在tmp/progressive-v2-theme/filmstrip。
- QTA隔离配置首次12套图标字体安装耗约1.3秒，真实全窗首次paint约1.4–1.5秒；与已就绪窗口打开媒体分开报告。新2byteskill通过官方quick_validate（UTF-8模式），不复写其他历史skills。
- 已读取完整用户接手正文、附图、失败HTML、最新状态/验收、ADR0018/0019及验证约定；正在追查原skills与当前代码。
- 从已有隔离工程定位V1未眠野.mp4、V2[NOTBAD]未眠野前段7.mp4；均1080p60 H264 Main，V2带B帧、V1不带。只读ffprobe及12s帧样本在tmp/progressive-v2-theme。
- 113711冷基线：15s内未达50%，V1/V2约1616ms首显；44可见格却wanted259/decoded69。113925首改：wanted44/decoded44、2持久容器公平轮询；解码首186/222ms，真实paint首1406ms即全44格。首次Qt绘制1378ms需另查，未声称500ms首显已通过。
