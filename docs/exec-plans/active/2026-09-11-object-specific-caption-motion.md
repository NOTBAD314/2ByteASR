# 纸牌、冲压与CRT物件动作重制

## Goal
按用户粘贴的完整反馈，将上一轮约7.5分三稿改为各自拥有物件、材质和文字因果的高级主题。先无字装置、再语义正文、再整段动作；保留C已成立的实体机壳。完成同源HTML/Studio/真实成片与性能验证。

## Non-goals
不改用户数据schema，不改ASR/播放全架构；不上传本地文件，不调用外部视觉审核；不用本地作者稿冒充模型服务生成结果，不宣称用户认可。旧cue边界性能计划独立保留。

## Acceptance criteria
- A抽牌翻面后油墨落版，3秒cue可见印字450–580ms，无左到右擦字、金属光扫、bounce。
- B实体冲压机构、金币接触与浮雕显字有因果；$按实测字面几何/视觉居中；慢速不等间隔、不同层次反光，不等周期复制。
- C保留实体橄榄CRT；亮线开机、分区不对称信号锁定、低强度玻璃内扫描/噪点、关机收点余辉，无整句左右滑入。
- 三稿无字装置、浅/深/游戏背景均实屏检查；10/30/60%入场与中段退场轮廓可区分；保持段正文稳定。
- Cubic 11实际加载；1920x1080；100/300/500ms短cue，1.5/3/6秒节奏；精确0/build-end/hold/resolve-start/EOF正反seek、长中文、安全区、无残帧。
- Studio真实导入/静音短播/seek/保存重开与实际编码同源；有前后性能对照；独立包内源与字体身份验证。
- 交付源文件、三份再生成HTML、无字图、动作关键帧、节奏参数、测试命令与结果、runtime是否变化及未决问题。

## Current state
入口93d5660，唯一既存未跟踪dist-prev。当前源为scripts/author_balatro_material.py，三稿在examples/web-themes/balatro-material-20260911；所列下载文件名在仓库/Downloads/attachments未找到，现有源与用户引用选择器、参数一致，以可核对源继续。前轮已完成工程门，不等于本轮审美认可。

## Tasks
1. 有界公开搜索、审计现有轨道，保存各稿2–4动作原则和DESIGN。
2. 修改真正作者源，分离三稿视觉层与动作；无字先验，再加字与时序。
3. 新节奏/短cue/正反seek/字体/$居中/性能/编码对照，逐项读图返修。
4. Studio与独立包验收，交付与文档收口，分块提交。

## Verification strategy
所有临时工程/配置/日志在tmp/balatro-object-motion。新候选目录独立保存，旧稿为对照。单一paused GSAP MotionSpec，主题级测试与真实像素互补；同条件比较旧新LIVE帧间隔与渲染耗时。GUI自动静音播放每次≤8秒。

## Findings
- 用户指出的共用type-scan/foil/CRT层与左右clipPath均在当前source存在，不能用换色视为物件重制。
- A现有500ms build只给文字340ms；3秒cue的现有上限600ms，拟让510ms印字覆盖0.15–1.0，无需先动编译器。
- Web搜索工具404，agent-reach Exa未配置；按公开网页读取路径做一次有限补充，失败不扩展为搜索项目。

## Decisions
优先保留现有20%/15%与≥65%阅读窗口，不重写runtime；不使用全局随机/定时器、不增加动态DOM。三个作者定义独立，只共用结构安全、字体、时间轴基础。

## Progress
已读取用户全文、入口/当前状态/相关plan/ADR/验证规范及实际作者源。开始有限参考搜索与动作设计。

- 原始source已拆成paper/mint/television三个作者定义，共享仅字体/语义布局。A510ms油墨过程、不横擦；B上下模/币缘/浮雕，7条保持动作均不重复；C保留实体造型、局部信号锁定和关机余辉，未改runtime。
- 首轮六时长实屏：A/C全部通过；B唯一失败为美元字面相对币圆心(-3.5,-3.0)像素，已按真实差分像素移(3.5,3.0)，不是猜top。正反seek、短句清场与字体其余通过。原失败保留tmp/balatro-object-motion/object-check。
- 新发现生成适配仍强制六旧Balatro类，已去除此模板化门，保留主题声明/作者材质图层/实际像素审核；40项主题、字体、动作、创意回归通过。新生成上下文记录用户本轮约7.5分负评，不挪用给新稿。
- 30fps采样暴露余辉若从2979ms开始会落在帧间，C已提前到最终编码帧可见的时间窗，再做视频解码核对。
- 有限搜索结果：web工具404、Exa未配置、Google需验证码而止、GitHub一次EOF/一次无结果；成功读取[卡牌翻面原作者教程](https://3dtransforms.desandro.com/card-flip)、[GSAP seek](https://gsap.com/docs/v3/GSAP/Timeline/seek()/)、[CSS transformOrigin](https://gsap.com/docs/v3/GSAP/CorePlugins/CSS/)、[steps](https://gsap.com/docs/v3/Eases/SteppedEase/)。采用枢轴与面分离、显式时间定位、受控阶梯校准；金属/CRT物件原则为本轮独立设计推导，不冒称已看未取得的参考视频。三稿各2–4原则见DESIGN，不另写搜索报告。

## Blockers
暂无；缺失下载别名不阻止对同内容source of truth修订。

## 源码里程碑 · 工程检查
- 59项定向及兼容回归通过：object_caption_motion、caption_creative_pipeline、material_draft_validation、material_font_stack、theme_motion、web_theme_pipeline、build_identity。Qt测试首次受沙箱DLL加载限制，使用隔离配置的本机运行后通过。
- 完整HyperFrames三稿均ok，布局/动作/对比度0错误；B两条退场最后帧整体淡出小字对比度warning保留。修正A脚注、B LUCKY、C CH01真实低对比度。桥接器将显式aria-hidden材质副本映射为装饰层，主正文与微文案仍完整检查。
- Cubic的美元Range含未绘制字面，转动后的轴对齐矩形与LUCKY相交；只豁免该美元盒的overlap检查，实际像素验证另要求美元与LUCKY≥8px间隔，仍检查两者对比度。币缘圆弧旋转裁切标记为有意装饰裁切。
- 最终六时长/无字与三背景/生产编码/前后Studio性能正在顺序运行，尚不据源码门宣称全验收。
- 实际C逆向2970ms暴露约1074×1.5px的压缩玻璃纹理残留，CSS状态相同而GPU输出不同。已在resolve .58–.64关闭玻璃层，使显式亮线接管；没有更改runtime或放宽阈值。新增99%近EOF双向实屏采样及关机职责测试；修后21项生产门全部通过，失败证据保留production/C，最终为production/C-final。最终B真实美元偏移(-0.5,0)px，与LUCKY字面净距13px。
- 最终A50/B52/C50项六时长像素检查全部通过；各21项生产runtime门、3秒90帧实际ProRes与六张解码对照通过。C解码2966.667ms实图已看，只有中心余辉、没有长线，EOF透明。三稿完整HF最终ok；59项回归复验通过。
- 同机串行Studio旧/新各3次真实导入APPLIED与约3.16s静音短播通过。LIVE平均帧处理ms：A59.354→59.156（−0.3%），B56.115→57.455（+2.4%），C58.865→54.784（−6.9%）；旧50/52/49帧，新49/50/52帧。未见明显性能下降；已有约16fps限制保留，不能把30fps编码当成LIVE指标。
