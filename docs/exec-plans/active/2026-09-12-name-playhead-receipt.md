# AI 名称契约、播放头长尾与完成页继续验收

## Goal
承接 22dce5c / cli-playhead-html-20260912-r6，解决请求 fbbc674ba397498e8d0d0c91ba017d81 的主题名称故障、字幕边界播放头长尾，以及附件完成页布局与真实码率/耗时。修改实现，源码和独立完整 onedir 分别验证，不 push、不替换默认启动器。

## Non-goals
不回退已验证字体/预设/PTS/生产解码/seek 合并/PlaybackClock/HTML 常驻浏览器/确定性相位/取消与缓存；不改用户工程、配置、旧交付目录。普通播放不加同步 repaint 或第二时钟，不降低帧率或删字幕效果。

## Acceptance criteria
- [x] 指定请求安全取证：身份、类型/顶层键、解析路径、name 全链、历史与重放 traceback 分开；字段路径与恢复建议。历史完整 traceback/活跃 Provider operation 未留存，缺失明确记录。
- [x] 单一输入边界规范化 id/name；合法别名、一次仅元数据 repair、安全可编辑 fallback；类型/长度严格验证、原子保存/重开；用户列出的失败先验与通过测试。此项为源码契约测试，真实正常入口闭环另列未通过。
- [ ] 正常 AI 设计入口真实生成→预览→应用→保存→关闭→重开，源码和冻结独立复验。
- [x] 同窗口分层探针覆盖 mpv/Clock/target/update/paint/dispatcher/heartbeat/cue/list/inspector/overlay/HTML/GIL/native；逐模块消融，有最大长尾完整时序。44组安全汇总与6份同run最差窗口已归档；Python线程/Qt/native观察不冒充ETW内核锁证明，light缺失层明确保留。
- [x] 真实工程等价副本，普通/静态高级/HTML、单/双轨、选中/无选中、列表/属性显隐、暂停跳转、新主题及 125/150/200% DPI；至少连续 1000 cue。源/包六条件、源码1000及包内detail/light两个1000完整；此项为覆盖，不代表下条性能或真实视频PTS通过。
- [ ] 严格播放门：边界 paint interval P99≤20ms，max≤33.4ms，heartbeat≤50ms，边界/普通 P95 差≤4ms；未过逐条标记，A/V、播放意图和最终 seek 保持。
- [x] 完成页上方预览/信息底线明确对齐，16:9；全宽均分 56–64px 主按钮、统一次操作、Enter/Esc、窄窗可滚动；宽/中/窄×125/150/200% 实际截图。源码/新包六组各62门通过。
- [x] receipt 当次最终容器码率与 bytes×8/duration 校验；开始至发布 monotonic elapsed，真实字段与缺失/错误交互验证。最终新包真实receipt耗时11.172/11.344/11.422秒。
- [ ] 相关回归、三条真实导出及普通/静态≤10%退化门，完整 onedir Build Truth 和独立包内验证。三路、性能差异、Build Truth、P6.2/取消已通过；根扩展2个旧用例及AI面板/静态旧测试桩仍失败，完整项不勾通过。
- [x] 更新 PROJECT_STATE、受影响架构、交付 README、文件/提交清单和所有未通过门。尚有未通过项，保持active，不移completed。

## Current state
新独立完整包为9683056 / SourceSHA be435c60…，已完成源码和包内独立验证。完成页六组DPI各62门、源/包P6.2各22门、取消各27门、三路完整解码及普通/静态≤10%差异通过；相关旧用例失败仍保留。真实AI最终包15帧技术通过但视觉拒绝，无apply/save/reopen。两个包内1000段均完整2000cue但严格四门均失败：detailed P99/max39.482/108.781ms，light41.880/76.341ms；mpv真实视频PTS仍不可用。完整目录、所有实测/限制及后续定位边界见本轮交付README。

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

- 播放正式关键对照 `frozen-key-{none,no-gc-budget,coarse-elapsed,workspace-opaque,consumer-8ms,light}` 六组同 SourceSHA `0a810dc2…` / 实际 DPR1.5。8ms 仍 P99 33.939/max42.101ms，主进程单核 CPU61.5%→89.0%，不进生产；同源 light 与 detailed 长尾相近，探针开销不是全部解释。更早10组消融源文件发生变化，仅作探索；GC压力独立组实际DPR0.857，不能混入六组因果比较，真实129MiB压力触发常规GC恢复且保留62.112ms最差样本。
- `source-1000-html-complete` 修正后连续225.366秒/1×走完1000不同文本片段、双轨2000/2000cue均有区间内采样，末位置225270ms；原60fps视频仅stream-copy循环，接缝导致loop元数据平均59.99419666fps，未重编码降帧率。边界P99 43.127/max63.324ms、心跳43.263ms、边界/普通P95差11.619ms，严格门仍未通过；该light长测明确缺Qt/native/watchdog/worker层，不用另一次短测时序替代。暂停准确seek及mpv原生全HTML特效截图通过。
- `source-actual-{native,static,html}-{1,2}` 六实际工程条件全部完成，同SourceSHA `d47f7c32…`。1轨保留20条原文/时间；2轨明示复制原cue一次到第二speaker，40条实际参与播放。三路配方、真实125/150/200%DPR、session/timeline/scope选中与两整侧栏显隐均断言实际值；全cue采样、1×、暂停seek、选择不变与无编辑副作用通过。六组边界P99依次26.884/26.548/202.281/162.494/95.123/60.011ms，全部严格门未全过；静态1/2四项均失败（最大211.477/167.242ms），正在同条件detailed定位。全部6张原生图已读，实际字幕/静态效果/完整Balatro均显示；未选中的暂停截图仍有既有橙色transform handles，不宣称该视觉状态正确。
- 本阶段25组紧凑数据、BuildIdentity、provenance、全部失败字段及同次最差时序定位保存在 `tmp/name-playhead-receipt-20260912/playhead-evidence-summary.json`；原始失败未覆盖。审计追加提交 eb8736d/7504b09/fd17254/aea27d8，生产时钟/帧率/作者相位保持原最小实现。

- 静态真实项目 detailed 在同次222.635ms最差窗抓到 advanced-live-render 首遍soft_path、随后live-layers重复同样光栅与GUI提交交错；`_trace_frame_sample`没有调用，不能据代码猜它是本样本根因。9683056仅跳过无tracks且无effect_layers场景的第二遍层光栅；GLITCH/RGB_SPLIT隐式效果保留。可见旧settled对比三DPR最大RGBA量化差2/2/1（255量程），不称逐字节相同；新真实snapshot的Fidelity恢复动画、隐式效果和绑定共8项通过，两个旧P9B测试桩失败撤守卫后仍复现。实际静态修后detailed P99 173.631/max198.957ms、心跳110.457ms，仍四门失败；GUI提交最大100.513→5.548ms、rescale80.335→1.500ms，剩余最差窗是第一遍完整Qt文字阴影/描边光栅与GUI/watchdog调度重叠。
- 最终指定模块消融 `final-module-{none,list-highlight,autoscroll,inspector,overlay,html,waveform,snap}` 八组同SourceSHA `be435c60…`、实际DPR1.5、light、32段双轨64cue、正常1×全部走完；边界P99依次34.694/32.554/40.578/41.125/41.014/40.099/42.651/33.586ms，没有任何单项关闭让严格门全通过。overlay诊断组max96.998/heartbeat86.018ms失败原样保留。汇总现已包含35组证据；source-static1-after原生截图已读，完整静态正文/描边仍显示。性能时段已释放给根PTS/seek和统一构建，待新包六条件与detailed1000。

- 播放审计的暂停capture门仅核验PlaybackClock暂停/定位意图、pending归零、presentation位置及原生图片写出；上述“准确seek”描述不等同独立解码视频PTS验证。根最终包native/web seek因实际video PTS缺失未通过，应分别报告，不用本审计Clock检查替代。

## Blockers
2026-09-12续接：后续[MotionSpec/选框计划](2026-09-12-motion-repair-selection-bounds.md)已实现数值白名单修复、共享字体实际渲染选框及无选择隐藏，源/新EXE分别验证并交付独立包。该计划三次正常AI生成均技术拒绝，正常AI闭环仍开放；本文历史严格播放/实际mpv PTS/旧像素门不因新几何验证而关闭。

源码正常AI六次均有合法名称但技术/整组三稿门拒绝；最终包第七次661bcccc171345f689bb850d6eba8944三稿技术与15帧生成成功，真实审核reject_all，未选用/应用/主题库保存/工程保存/新进程重开。三稿碎笔画的精确光栅原因尚未独立确认；不改原稿或虚填评分过门。严格播放门仍未过，活动计划保持开放。暂停视频实际PTS均缺失，Clock落点不替代实际视频帧证明。外部agy图片审查遭自动审批拒绝后已使用本地读图补充，不绕过外传限制。

## 构建与后续复验进度
- `5835857` 正常界面取消审计源码27门通过，442.567ms，真实HTML进程树退出/同目标竞争旧副本SHA不变/无receipt；前两次审计自身的进程归属及命名管道误判保留。
- 源码三条输出补充逐帧PTS独立检查：各3453帧、严格递增、所有帧60fps网格误差0。原生/HTML seek正常入口的目标与原播放意图保持；真实视频帧PTS均未获mpv回传，不能据T5 position fallback冒称已看到对应视频帧。HTML鼠标反馈max37.893ms、heartbeat66.950ms，相关严格门未过。
- 9683056 / SourceSHA `be435c60a9d3b5ae9c7c637956629c71bc21a271e02a3ef61d58bba21c483bdd` 完整独立onedir已构建到 `dist/name-playhead-receipt-20260912-r1/2ByteASR`，216.722秒。Build Truth 570输入/558原文件/293编译模块/4主题资源零差异；默认根EXE、默认包EXE、用户修改的上轮README SHA均未变。包内复验与两种探针1000段均已执行，失败明确保留，不据构建成功关闭计划。

### 播放复验 Progress（最终包，保留未通过）
- 新onedir六实际条件全部完成，进程内均为9683056/be435c60、packaged=true。native/static/完整Balatro HTML各真实1/2轨（20/40条原时间cue）全部实际经过，实际DPR1.25/1.5/2、整块列表/工具显隐、模型选中值核实。native1/2边界P99为20.9364/26.0192ms；static1/2为92.2246/80.0679ms，HTML1/2为90.8142/57.3245ms，严格门均未全过。包static1 detailed全程167.5535ms最差在普通区间，不能只报告较低的边界103.3099ms；同次503事件完整窗口归档。
- `package-1000-html-detailed`连续225.3069秒、双轨2000/2000不同cue入口全部采样，末Clock225278ms跨完末cue225250ms。边界P95/P99=31.7548/39.4816ms，全程max108.7807ms，心跳86.1220ms，边界/普通P95差11.9084ms，四严格门均失败。最差480事件同次窗口确有Gen2回收61.6469ms，占apply74.5401ms/compositor73.7242ms主要部分；audio_graph生成式仅为当时触发位置，不能证明音频签名计算独占61ms。
- 新增同最终包/同夹具/DPR1.5/1×的独立`package-1000-html-light-control`控制，连续225.3070秒同样2000/2000。边界P95/P99=32.6185/41.8800ms，全程max76.3407ms，心跳59.5069ms，P95差12.2664ms，仍四门全失败。light私有增长70,782,976bytes、播放期间GC延后仍held；detailed增长135,507,968bytes达到128MiB恢复触发值后发生Gen2长尾。说明详细探针可能影响策略恢复时机，但不能解释全部长尾；两次原始失败均保留，未筛选较好样本替代。
- `package-new-ai-32`使用最终普通AI真实生成、技术合法但视觉reject_all的原样A隔离夹具（SHA e47a3cab…），64/64cue。P99/max28.2359/37.0947ms、心跳36.6563ms、P95差6.0847ms；未通过严格性能门，也不代表正常AI选择/应用/保存/重开成功。全部包内native/static/HTML/newAI/1000原生截图实际逐张查看；newAI左上偏置缺陷仍保留。
- 安全播放证据已归档到`docs/reports/archive/2026-09-12-name-playhead-receipt/evidence/playback/`：README含source6+final6+三个完整1000+newAI指标/实际条件、固定源码基线+7开关共8组；metrics共44条，6份同次完整worst、12份raw结果/压缩events的SHA清单、8张测量后原生图。静态2/2/1量化差与alpha分层取整一致但精确机制未独立证明；capture只验Clock意图、不能替代独立视频PTS失败门。两个不完整/错误DPR历史样本继续标明限制。所有性能进程结束，源码与EXE保持冻结，活动计划不能因证据归档关闭。
