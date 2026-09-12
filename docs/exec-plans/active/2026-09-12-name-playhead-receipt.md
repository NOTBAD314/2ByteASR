# AI 名称契约、播放头长尾与完成页继续验收

## Goal
承接 22dce5c / cli-playhead-html-20260912-r6，解决请求 fbbc674ba397498e8d0d0c91ba017d81 的主题名称故障、字幕边界播放头长尾，以及附件完成页布局与真实码率/耗时。修改实现，源码和独立完整 onedir 分别验证，不 push、不替换默认启动器。

## Non-goals
不回退已验证字体/预设/PTS/生产解码/seek 合并/PlaybackClock/HTML 常驻浏览器/确定性相位/取消与缓存；不改用户工程、配置、旧交付目录。普通播放不加同步 repaint 或第二时钟，不降低帧率或删字幕效果。

## Acceptance criteria
- [ ] 指定请求安全取证：身份、类型/顶层键、解析路径、name 全链、历史与重放 traceback 分开；字段路径与恢复建议。
- [ ] 单一输入边界规范化 id/name；合法别名、一次仅元数据 repair、安全可编辑 fallback；类型/长度严格验证、原子保存/重开；用户列出的失败先验与通过测试。
- [ ] 正常 AI 设计入口真实生成→预览→应用→保存→关闭→重开，源码和冻结独立复验。
- [ ] 同窗口分层探针覆盖 mpv/Clock/target/update/paint/dispatcher/heartbeat/cue/list/inspector/overlay/HTML/GIL/native；逐模块消融，有最大长尾完整时序。
- [ ] 真实工程等价副本，普通/静态高级/HTML、单/双轨、选中/无选中、列表/属性显隐、暂停跳转、新主题及 125/150/200% DPI；至少连续 1000 cue。
- [ ] 严格播放门：边界 paint interval P99≤20ms，max≤33.4ms，heartbeat≤50ms，边界/普通 P95 差≤4ms；未过逐条标记，A/V、播放意图和最终 seek 保持。
- [ ] 完成页上方预览/信息底线明确对齐，16:9；全宽均分 56–64px 主按钮、统一次操作、Enter/Esc、窄窗可滚动；宽/中/窄×125/150/200% 实际截图。
- [ ] receipt 当次最终容器码率与 bytes×8/duration 校验；开始至发布 monotonic elapsed，真实字段与缺失/错误交互验证。
- [ ] 相关回归、三条真实导出及普通/静态≤10%退化门，完整 onedir Build Truth 和独立包内验证。
- [ ] 更新 PROJECT_STATE、受影响架构、交付 README、文件/提交清单和所有未通过门；全部满足方可移 completed。

## Current state
入口工作区已存在用户修改 docs/reports/archive/2026-09-12-cli-playhead-html/README.md 与未追踪 dist-prev-8f242df-prebuild/，原样保留。最新归档和相关活动计划确认上一轮严格播放性能未通过，不能沿用旧完成页视觉通过结论代替本轮附件要求。

## Tasks
1. AI 请求安全取证与契约修复（agent ai_name_contract）。
2. 播放长尾现态、逐项消融、最小优化及长测（agent playhead_tail）。
3. 完成页重排、receipt 统计、交互及截图（root）。
4. 串行源码回归、统一构建、包内独立复验和交付（root 协调）。

## Verification strategy
写入 tmp/name-playhead-receipt-20260912；用户来源仅只读。Qt 测试逐文件 offscreen，实际界面用现有正常入口审计与 headed 截图。性能测试独占时段，不与构建/渲染并行。外部视觉仅使用本轮授权的最小截图，不发凭据/原始工程/全部字幕。保留失败原始证据，不将合成解析器测试冒充正常 AI 入口。

## Findings
- 附件完成页主按钮局限左栏，次操作不同层级；缺少平均码率，耗时仅粗整数。
- 上轮冻结 native / HTML handler P95 2.897 / 8.112ms，但 paint max 49.736 / 66.212ms，新 AI 心跳 112.112ms；正常 clock_observe≈150ms 不是已证明根因。
- 指定 AI 请求已定位：DeepSeek / deepseek-v4-pro，generation 2；request.json现存operation d822a6de616a485b948db02d0a5fb670 可能是关闭草稿后invalidate写入值，不冒称Provider阶段实际operation。22032字符 fenced JSON，三候选的 generated_source.WebTheme 内都有合法 name，旧适配器误验外层。历史只有5帧stack，完整重放 traceback 另存不冒称原始。
- 本轮现态112 cue双轨HTML：handler P95 7.532ms，paint P99 34.978/max52.119ms，heartbeat max33.772ms。新严格门未过；逐项消融进行中。
- 完成页旧 actions.addStretch() 将主按钮留在左栏，preview AlignTop 与更高右栏失配；UI粗整数耗时来自成功回调时刻而非发布receipt。

## Decisions
- 三条独立子任务仅修改各自模块，性能/打包负载串行；不覆盖用户已修改的上一轮 README。
- 本轮直接附件请求优先于历史报告中的旧授权/次数限制。

## Progress
- 2026-09-12：完整读取附件请求和直接截图；已读最新交付核心记录与活动计划，分派 AI 和播放取证，开始完成页代码核查。
- 完整审阅全部35份active计划、PROJECT_STATE、studio/packaging架构和KNOWN_ISSUES；找不到字面README(3).md，以用户直接指定且有本地修改的最新归档README为交付资料，该文件保持原样。
- 完成页/receipt源码里程碑：全宽等分60px主按钮、同形式次操作、窄窗上下布局；共享receipt跨prepared job/重试记录开始到os.replace的monotonic耗时，最终容器bitrate与真实bytes/duration交叉校验。10项新增测试修前失败、修后通过（receipt-before.txt / receipt-after.txt），尚未headed与冻结验证。
- 首轮150%DPI真实普通字幕导出12.016s，最终80903943 bytes/57.55s，metadata 11246421 bps与计算11246421.268 bps相符。宽/中路径底线、三宽16:9、全部操作可达、真实Explorer选中文件、Enter/Esc/移动/失败/tooltip/再次导出设置均通过；发现旧QSS min-height覆盖setFixedHeight导致主按钮实际46px，已修QSS、待重验。边框1px导致审计内容边界应为29而非28，已修审计，以真实contentsRect为准。
- 150%DPI r2普通压制11.109s，宽中窄全部几何/交互检查通过，实际主按钮60px。e4debbd保存完成页/receipt里程碑。独立审查发现完整解码结束后至publish之间的取消竞态，新增最终取消检查，11项receipt统计/取消测试全过（新取消项先失败再通过），既有2项另过。
- agy外发本轮附件及两完成页截图被自动审批拒绝，原因为未识别附件中的针对性授权。未绕过，改本地逐图复核；不把它记为用户未授权或已获得外部视觉通过。
- AI里程碑e025b72：40项契约全过、旧源对应25失败/15通过（含新增符号缺失，不全冒称旧运行行为差），相关8文件73项通过。旧test_theme_v2_panel两失败已在旧源重现；一次旧tmp字体锁导致10setup-error的失败也保留，换新隔离目录后40/40。真实正常入口/冻结待验。
- 完成页125/150/200%DPI源码均已真实普通压制及宽/中/窄全部几何与交互验收通过，耗时分别11.047/11.109/11.266s；最终80903943 bytes、57.55s，容器11246421 bps与计算11246421.268 bps一致。截图保存在各completion-source目录。本地逐图复核150宽窄、125窄操作和200宽；无外部视觉通过声明。
- 根回归15文件逐文件隔离运行；14文件首遍通过，export_field_layout抓到新布局成员actions遮蔽QWidget.actions()，已改为primary_actions，定向重验通过，修前失败日志保留。receipt统计含最终取消保护11项+既有receipt2项通过。
- 正常AI首轮a55d056cdd794b98980048df041db02d三稿名称均合法，原始响应bytes/hash相符；复合class选择器被现有MotionSpec协议拒绝。e89d660补共享完整MotionSpec schema/提示与精确字段路径，12项修前失败、补后相关80项通过；原稿未修改，第二次正常入口待验。
- 播放最小改动接入后32 cue双轨短测：边界P99 34.787/max40.626ms、heartbeat max29.800ms，严格paint门仍未通过。64个cue独立采样、暂停及无编辑副作用通过，继续分析Qt绘制遍历延迟。
- fd9d5c2保存播放最小实现与分层审计：8项新增、既有Clock/seek/时间轴7文件123项通过；没有加入第二时钟或同步repaint。GC仅延后自动gen2，128MiB私有内存增量触发恢复阈值每1秒检查，不是内存硬上限；暂停/隐藏/关闭恢复，显式collect仍可运行。透明cursor仍受Qt backingstore遍历影响，workspace opaque消融未稳定通过，不入生产。
- 正常AI第二次a0c74b80d0984179a649ce54de56ff4b名称均合法，一稿from/to属性集合不一致（提示已明示，模型违约）；第三次4476630069394587b30a79d546de0d06采用显式opacity有限动画新brief，全部motion遵从但三稿把宿主容器写入stageHtml。进一步完整审查确认authored入口未承接旧v2技术附录，Schema也未约束stageHtml。原稿全保留，完整契约补全中，不把受限新brief说成复杂动画成功。
- 12933d5保护最终成片发布：不覆盖通过Windows原子rename/POSIX原子link实现，显式覆盖才replace；发布后通知/清理异常保留成功receipt并记warning，不触发编码重试。receipt/publish23项和既有队列/覆盖/回退5项通过；此后待真实三路径重验。
- 正常入口P6.2源码回归22门通过（source-p62）：实际媒体副本ingest、波形、真实filmstrip像素、同名合成XML配对、锁定拒绝剪切、解锁10刀、Undo/Redo、重锁、保存与on_ready后全新对象重开。审查提前修正旧脚本不等待异步open的假阳性风险；启动空夹具不再引用原媒体，QT与native截图分开验证，实际视频正常。
- source1000首轮按墙钟停止过早：最后位置224864ms，仅999段/1998个双轨cue采样，必须标覆盖未完成；P99/max36.326/49.740ms、heartbeat39.412ms，GC增长峰值67.5MiB。修审计按末cue结束而非预估墙钟判断，最多追加10秒同一次正常播放；失败样本保留，待重跑。

## Blockers
尚无外部阻塞；所有验收门待本轮证据，旧未通过项继续开放。
