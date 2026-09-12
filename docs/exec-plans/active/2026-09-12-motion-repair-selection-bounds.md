# MotionSpec 定点修复与字幕编辑选框

## Goal
在正常 Provider/Studio 入口实现一次白名单数值修复和真实渲染选框；完成合成素材真实生成、本人视觉审核、应用保存及新进程重开，交付独立完整包。不 push。

## Non-goals
保留 ±80、作者/名称/身份/保存契约、完成页/三路导出/P6.2/取消/Build Truth；不扩张修复严格播放四门、mpv PTS、旧 HTML 像素等价或 ASR。用户配置、工程、旧包及已有 README 修改均保留。

## Acceptance criteria
- [x] 两指定请求取证与本地副本重放；原稿存在且SHA保持，外发修复被拦截、完整整组仍失败分别记录。
- [x] 完整本地验证；只修 validator 标明的有限数值越界路径，一轮同 Provider patch，严格 diff、重验、取消/operation/generation/stage 与 receipt 关联。合成真实Provider通过，正常UI闭环另列。
- [x] 选框依据最终字幕主体/描边，字体 ready/稳定布局和单一坐标链路；无选择/播放无 handles，事件驱动失效，不每 tick 同步 DOM/repaint。仅声明可见像素几何，不包含超长/多行原排版修复。
- [x] 合成同句/短/超长/多行 × 普通/静态/HTML，125/150/175/200% DPI、缩放/resize/样式/选择/播放，真实截图与几何。源码96组与冻结12代表组分别记录。
- [ ] 最多三轮正常 UI 真 API 三稿，本人查看15帧、选择、应用、保存、退出/新进程重开一致。
- [ ] 聚焦与既有回归、三路导出/取消/P6.2；新隔离 onedir 与 Build Truth/完整目录、包内复验。
- [x] PROJECT_STATE、架构、交接 README/索引、分块提交，区分源码/冻结/本人视觉/未验证；未通过项保留active。

## Current state
入口 HEAD 459a4b2d9f0c666e6e0e95813e8c65f866eae9c9；已有修改 docs/reports/archive/2026-09-12-cli-playhead-html/README.md 与未跟踪 dist-prev-8f242df-prebuild/。历史构建为9683056，不能当当前HEAD。

## Tasks
1. 取证、复现与可控几何诊断。
2. 白名单 MotionSpec repair 实现、恶意/迟到/重放与真 Provider 入口。
3. 渲染主体选框实现与 headed 矩阵。
4. 正常 AI 闭环、回归、构建/冻结、交接。

## Verification strategy
新隔离目录 tmp/motion-selection-20260912；Qt 单测逐文件 offscreen，headed 审计经正常应用入口。只使用合成字幕/画面调用既有 Provider，不输出凭据。视觉由本助手直接读图；不调用外部模型审核。性能与构建串行。

## Decisions
用户本轮直接请求覆盖历史外部视觉/次数限制；不把历史计划的子代理分工当作本轮委派要求。

## Findings
- 现有 recover_generated_names 会先完整 WebTheme 验证；MotionSpec 越界在这里抛错，现有 repair_names 仅处理缺名，数值建议没有可执行 repair 协议。
- 现有 SubtitlePositionOverlay 自行用 Qt 字体估算文字代理；需对照实际源渲染与坐标实测后修复。

## Progress
- 已读取用户完整请求、截图、最新交接和当前入口状态，开始精确取证。
- MotionSpec typed range error、一次同客户端 patch/严格字段与结构 diff/完整重新验收/独立 receipt 已实现；28项新增与40项名称回归通过。首次沙箱 Shiboken DLL 拒绝访问不作为代码失败，正常本地隔离进程复验通过。
- 两历史原稿均存在。cfd03 实际另有 track4.to.rotationY=180、B rotation=360 和 B/C 的 backgroundPositionX="0%"/"100%"；严格只改单字段不能关闭整组，此事实不会被隐去。fbbc 有两处 ±180。历史有效prompt未持久化，依据当时堆栈与源码可核对构造路径，但不能冒称保存了请求HTTP正文；新请求补存真实有效prompt/hash/schema/client type。
- 已定位选框源码差异：Qt代理使用基础style并强制按viewport软换行；高级/HTML渲染使用解析appearance与transform、实际字形。可见性判定仅查播放头cue，漏查人工selected_id。新几何通路与headed取证进行中。

## Blockers
正常UI三次上限已用完：87a3399c 三稿DOM同构、70a3d711 非数值backgroundPositionX、9ece6688 data:image/svg+xml安全门，均未进入可视审核。不能宣称15帧/选择/应用/保存/新进程重开完成。

历史外发数值修复被自动审批拒绝（理由：未认可具体历史响应派生数据外发授权）；未执行、未绕过。严格本地副本重放：cfd03仅单字段180→70后仍有其余越界；fbbc两字段±180→±70后仍因GSAP stageHtml非空失败，原文件SHA保持。历史严格播放/PTS/像素门按原状态保留。

### 真实修复及几何里程碑
- 合成夹具经同一生产request_motion_patch/同一DeepSeek客户端真实修复，父c1564f73294c4971a9cfae255d52db88 / repair3198d5f184644ad9b17e2a87566addfd，2.234s；唯一tracks[0].from.rotationY 121→80，严格diff及完整三稿验收通过。它是合成真实修复，不能冒充正常UI创作闭环。第一次独立合成请求返回根数组，被严格边界拒绝；补强生产显式对象包装后新独立请求成功，未在一次生成中循环。
- 原生mpv未收到随包fonts目录，日志确认Heavy回退雅黑；现显式sub-fonts-dir，与FFmpeg/libass测量使用同份字体。静态最终显示光栅、HTML同页fonts.ready+稳定布局+真实alpha、原生实际ASS光栅经单一viewport→contentRect链路，外加4逻辑像素padding。
- 175%DPI三路×四文本×两字体24组、344项几何/取消选择/播放检查通过；本人读图发现超长单行原排版超画布、静态多行被旧路径合并，不能据几何门宣称排版全通过。拓展字距/粗细/拖动缩放和切cue的真实测试又暴露native拖动临时提升LIVE的所有权差异，改为消费当时可见最终光栅，正在重验。
- 16文件聚焦回归：200通过/4失败/0跳过，14文件通过。p24b_overlay_geometry两旧测试桩缺resolved_caption；round19旧setInterval期望和缺position_overlay测试桩各失败。两文件在入口459a4b2完整必要资源副本分别1过2败、4过2败，失败一致。首次round19副本漏renderer/fonts而额外失败的无效基线日志亦保留。Node语法与diff空白检查通过。
- 最新125%DPI完整24组512项通过，字距/粗细/描边、缩放预览、切cue、resize和无选择/播放隐藏均包括。本人查看原生/HTML同句及多行拖动截图，文字描边与选框一致；150/175/200继续串行。
- 四DPI最终矩阵各512门，96组/2048通过；同SourceSHA0908e32b…，特殊HTML scale1.15/字距3/行高1.35/全屏扫描线另18门通过，本人看图确认扫描线不撑大选框。超长/多行原排版限制不因此关闭。
- 源码P6.2正常入口22门；三路导出普通11.288246s/静态29.811348s/HTML107.203971s，通过实际应用/保存/新对象重开与导出。独立全片解码各3453帧/1080p60/60fps逐帧PTS/音频SHA/3尾帧/20cue保持像素通过。正常UI取消27门、513.3885ms，旧成片副本及来源SHA保持，所属进程退出。
- 正规入口编译通过，232过5败上限停止；入口459a4b2三文件同样22过5败。发布卫生旧备份/既有成片等仍失败。准备新的独立完整onedir，不替换默认入口。
- 新完整onedir构建成功：6333101 / SourceSHA0908e32b…，86.723s，独立dist/work/cache。575输入/563原文件/296编译模块/4资源Build Truth零差异；旧启动器/默认包EXE/用户README hash保持。
- 最终EXE四DPI同句/Heavy三路代表组每档64门，共256；特殊HTML全屏扫描线/scale1.15另18门通过，本人直接查看包内普通/静态/HTML及取消选择图。冻结只复验代表组，不将其写成源96组全部在EXE重跑。
- 离线caption self-test新包12过1败，fitted_single_line失败；源码和旧9683056独立包同结果。180px夹具measured_width2343.06 > max_width1814，字体已加载，不改字号或测试门换取通过。包内真实Provider数字修复未独立外发，不能以compiled identity冒充该项。
- 最终EXE P6.2 22门、正常取消27门/398.4746ms、三路输出11.474272/28.194022/107.128808s。独立每份3453帧/60fps所有PTS网格/音频SHA/3尾帧/20cue像素通过，三个文件分别与源码SHA一致。普通/静态相对旧9683056为+1.10%/−4.08%，单次回归≤10%门通过，不延伸为严格播放性能通过。
- 完整独立包16,270文件/1,769,279,149bytes，EXE SHA ac782e40ba8c6323bfb7fab71a126f4119fc50a691aa9cff5638b72930302c76；默认根EXE/默认包EXE/用户旧README SHA保持。本人直接查看包内选框/无选择与实际成片解码帧。交接在docs/reports/archive/2026-09-12-motion-selection，证据按字节保留，避免Git换行转换破坏SHA。AI正常闭环/排版/旧严格门未全通过，计划不移completed。
- 最终逐文件核对通过：16,266个COLLECT构建输入与包文件SHA一致，现存16,270文件与清单一致；额外4个仅为隔离冻结验收生成的启动日志和Remotion缓存，逐路径记录来源。33个本地链接有效，保护文件不变，限定凭据扫描未发现匹配。初次严格清单拒绝及校验器自身待生成链接失败日志保留；修正校验器对已核实运行产物和自身输出的处理后31.063s复验通过。构建后生产文件无变化。
