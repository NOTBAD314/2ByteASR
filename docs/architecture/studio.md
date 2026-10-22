# Subtitle Studio 架构（播放 / 视觉双渲染 / 编辑导出）

## 2026-10-22：按文字位置拆分（Ctrl+Enter）；“重新对齐字词时间”开放给所有有对齐器的语言（源码，未打包）

用户要求：选一个文字位置时找对应的可靠声学切点，能独立对应的字按字切，不能的保留为整体或提示重新对齐（[计划](../exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)第 4 步）。

- **入口**：时间轴行内编辑框里 Ctrl+Enter（`_TimelineInlineEdit.split_requested` → `WaveformTimeline.text_split_requested`）；时间轴右键“按文字位置拆分…”打开编辑框（光标在末尾）并在状态栏提示；样式面板字幕文字框 Ctrl+Enter（`page._cue_text_split_shortcut`）。编辑框里改过的文字先提交再拆。行内编辑框不加右键菜单：菜单弹出会让编辑框失焦而提交关闭。
- **决定**：`timeline/text_split.plan_text_split`（不依赖界面）。位置取光标后第一个内容字。分级来源依次：重新对齐回执里的 `boundaries`（工程时钟）→ 字幕的 `cue-align:` 证据行（按证据引用查；拆过的字幕读自己那一段，`boundary_grades.slice_rows`）→ 都没有时按字词时间判“只能整词 / 未分级”。可独立切：时间取 Studio 当前字词时间（工程时钟）两侧字词空隙的中间（≥ 20 ms 才算空隙），否则取右字起点，不换算证据时钟；只能整词：给左右最近的可独立切位置；不可靠：先给“重新对齐这条字幕，再在这里拆分”，再给最近的可独立切位置，最后是“仍在这里切（时间是估算的）”。
- **提交**：`StudioCueController.split_at_text` / `commit_text_split`（`split_cue_command`，一步撤销），菜单 `_offer_text_split`（`page._text_split_menu`）。
- **重新对齐**：`studio_realign` 按工程语言（`aligner_language`）运行，用时间轴所选的对齐器（选了 MFA 就用 MFA），再用 `cue_forced_alignment.second_opinion` 与 `SpeechBand` 分级，写进回执（`boundaries`、`boundary_policy`、`boundary_second`）；完成后按原位置重新规划这次拆分。菜单名改为“重新对齐字词时间（{count} 条）”；日语专属的停顿校正与 CTC 两项不变。
- **回执**：拆分时 `caption_replacement_receipts` 给两半各留自己那一段分级，合并后去掉分级（需要重新对齐）。
- **修正一个旧问题**：重新对齐写进回执的字词 `evidence_ref` 是 `realign:<id>`，`cue_word_alignment._independent_words` 把它当成“来源缺失”拒收，重新对齐后反而读不到字词时间（日语版本来就有这个问题）；现在与 `term:` 一样接受。
- **检查**：`tests/test_chinese_final_cue_alignment.py`；真实窗口 `scripts/verify_text_split_headed.py`（场景 `text-split`，私有桌面、源码运行、隔离数据，只读借用模型与 MFA 运行环境）11 项通过。截图里暂停画面的原生字幕在打开编辑框和拆分后都与选框文字叠在一起，打开编辑框前就有，判断与本轮无关，没查。
- **声学时间与显示时间（同日，计划第 5 步）**：字幕起止是显示时间；声学起止由 `timeline/acoustic_span.acoustic_span` 从不可改的对齐证据读出（Studio 当前字词时间的首末实测字词，两端分级来自 `text_split.graded_positions`），不存进工程。时间轴在每个宽度 ≥ 24 px 的字幕方块下方 5 px 画一条细线（`WaveformTimeline._paint_acoustic_span`，`acoustic_span_of` 按字幕状态与回执缓存）：两端都确认是实线，否则虚线。手动编辑的时间变化由 `projects/timing_journal.TimingJournal` 订阅运行状态，按条追加到应用数据目录 `timing-journal/<工程名>-<路径散列>.jsonl`（撤销、重做也是新行；撤销拆分时被删的半条按“快照里有、工程里没了”补记）。

## 2026-10-21：批量替换只剩查找 / 替换；AI 清理与「应用术语库」各自成窗

用户反馈「字幕文本工具」四个分页难用、空白多。现在 `studio/studio_find_replace.py` 里三个窗口共用 `_TextPreviewDialog`：可勾选的预览清单、`PreviewBinding` 新鲜度检查、词库快照摘要检查、一次 `BatchReplaceTextCommand` 应用与关闭时取消后台校对；各窗口只放自己的输入区，并用 `_current_scope / _row_text / _row_html / _apply_extras / _after_apply` 说明自己的范围、行文字、撤销标题与学习规则。

- `FindReplaceDialog`（「批量替换」，Ctrl+H / Ctrl+F）：查找 / 替换两行、范围、对调按钮，选项是可勾的标签按钮（`findOptionChip`，`TabFocus`，点了不抢输入框焦点）。预览行的纯文字仍在清单项里，另由 `_PreviewRowDelegate` 按 `PREVIEW_HTML_ROLE` 画成“时间 + 原句（删去的字）/ → 新句（换上的字）”，颜色按当前主题从 `danger / success` 混到输入框底色。两个输入框的事件过滤器接住 ↓ / ↑ / Enter：Enter 先比对 `_preview_query`，预览没跟上输入就先重新预览再应用；所有按钮关掉 `autoDefault`，Enter 不会再触发对话框默认按钮。手动替换仍记人工学习，正则不记，勾「记录为本工程已确认实体」时写本工程确认回执。
- `AiCleanupDialog`（「AI 清理」）：从字幕列表标题「AI 校对」旁的按钮打开（`studio_ui._open_ai_cleanup`），清理项也是标签按钮；应用记 `cue.ai_apply`。
- `GlossaryReviewDialog`（「应用术语库」）：原第四页的全部行为（所选词库本地预览、按当前词库 AI 校对线程、本工程已确认实体复核、确认名称关联）。工作台不再提供入口（AI 校对已覆盖），完成页的「重试未完成 AI 校对」（`app/completion_retry_ui.py`）和「用当前词库重新校对」（`app/ui.py`）打开它。
- 「文本整理」页不再出现；`studio_text_tools.tidy_text` 等函数保留。整理句尾空格可在批量替换里用正则 `\s+$` 替换为空。
- 工具栏：`chinese_script_button` 不加进工具栏，只经 `_studio_toolbar_overflow_widgets` 出现在「•••」的子菜单，也移出 `_hub_toolbar_hidden` 与收起顺序（否则切回工程库时会被 `setVisible(True)` 显示成无父窗口的按钮）。`report_problem_button` 显示「回报问题」文字，`emphasis="warning"` 由 `studio_qss` 画警示色外框。

验收：`scripts/verify_batch_replace_headed.py --theme grape|warm --zoom 100|120`（场景 `acceptance/batch_replace_audit.py`）。计划见[2026-10-21-batch-replace-dialog](../exec-plans/active/2026-10-21-batch-replace-dialog.md)。

## 2026-10-21：日誌接入現行 0.8.1 的完成邊界

合流以 daily-stall 固定來源為基底，保留既有設定單例、工程／會話／revision／目標語言守衛、保存及卡頓修訂。背景任務的拒絕原因在早退處記錄，接納事件在真正資料套用之後記錄，使用原任務上下文串接 `data.commit`。標準記錄持續開啟，限時詳細模式不影響標準事件與 GUI watchdog；回報窗口由主窗口持有，關閉及背景工作完成共同決定釋放。

來源、實際 EXE 和量測分開保存；MFA 新增修正由另一任務處理，本輪未合入。詳見[診斷架構](diagnostics.md)及[固定來源交付](../../releases/diagnostics-081-integrated-20261021/README.zh-TW.md)。

## 2026-10-20：日常版的编辑等待与工程隔离

当前日常构建减少了几处可确认的额外开销，但长时间编辑延迟仍未完全关闭。自动保存使用紧凑序列化，保留原子写入、同步落盘及代次检查；手动保存约定不变。就绪阶段仅按原字幕是否含汉字决定准备中文词库，中文译文不会触发英文工程的额外准备。

暂停播放立即恢复正常 GC；延后的主动全量整理会检查编辑/指针忙碌状态及期间是否已经收集过，不在用户输入时重复执行。翻译对话框在发送、接收和采用建议时验证工程对象与会话代次，同时保留防重复请求及完成后恢复控件的既有行为。

时间码框取消冲突的样式宽度约束。诊断采样沿用有界队列、大小和时长限制；本轮固定日常的实现与验证范围见[交付说明](../../releases/local-daily-20261020-stall/README.zh-CN.md)。正在进行的统一诊断重构是另一个任务，后续合流须保留本轮保护。

## 2026-10-20：工作台統一日誌與問題回報

工作台頂部、說明與設定共用 `support_dialog`。命令先記焦點／選取與操作 ID，StateTransaction 記真正提交／回滾與 revision，view 套用記結果狀態，並保留有上限的雙語關聯、時間座標、捲動和播放器意圖。背景翻譯結果按啟動工程與原文字樣守衛；正常事件預設開啟，內容附加獨立選取。完整欄位、容量與分享規則見[診斷架構](diagnostics.md)。

此輪獨立 support-diagnostics 測試包來源與其他候選不同；診斷新增的證據不代表自動播放、譯文合併或使用者原生閃退在所有版本都已修復。

## 2026-10-20 晚：打开工程保持暂停，本地合并保全译文

`MpvCanvas.load` 清除旧播放意图，按媒体加载 generation 拒绝旧就绪回调；媒体就绪与工作台可交互分别成立后，只有明确的用户播放意图才可启动。关闭、取消和切换先暂停并清理意图。双语就绪按原 cue ID 是否已渲染判断，允许同一 cue 的译文伴随行，避免暂停时永远等不到数量相等。 2026-10-21 连续切换还发现缓存已准备却未提交场景：hydration 期间略过的 ready 回调，在暂停后没有播放 tick 重试；就绪流程在播放器准备好后按当前帧提交场景，沿用既有去重和实例/版本保护，不靠延时猜测。失败显示可复制信息，加载阶段与恢复候选读取前后都有诊断；这不等于已经解释原生 access violation。

普通合并命令在同一运行态事务里更新原文、字幕 ID、字词记录及翻译快照。已有译文按原顺序拼接，重复句保留；被消费的 ID 不再留活动译文，来源写在 merge_sources，撤销恢复各自完整记录。缺译和原本过期的部分仍标需要更新；人工译文保持。不会因本地合并调用 API，重新翻译沿用现有实例与正文 revision 守卫。

工具栏保留带文字的“双语 / 翻译”和独立“API 用量与费用”。选单在打开时读取最新选择并显示禁用原因；直接携工程启动后进入 AI 设置，先按需建立 Home 所拥有的共享控件，继续使用原翻译窗口与范围。说话人管理显眼位置提供当前工程开关、实时姓名示例，显示与导出继续使用同一前缀视图。字幕简繁转换先选择选取／全部与中文原文／译文，日文原文不可误转，中文译文转换单次撤销且不动时间。

## 2026-10-20：独立反馈候选的最终行为

`feedback-candidate-20261020` 集成设置生命周期、绑定工程实例／cue revision／语言的翻译、显示视图姓名、实际请求费用账本及插入目标保持；新增目标在明确 seek／E／改选前不受迟到播放观察改写，播放高亮仍独立推进。长姓名按原位置可用宽度换行，双语与字词动画不伪造来源。最终同包 46 项操作、18 项真实影片、101 项编辑、27 项一致性、9 项独立导出与草稿恢复通过；源码位于隔离分支，构建输入以[已完成计划](../exec-plans/completed/2026-10-20-settings-editing-translation-download.md)指纹为准。长期边界见 ADR 0139／0140。

## 2026-10-20：输入、派生预览、保存和草稿各自推进

输入控件立即处理字符、游标和IME；画布派生预览按200ms节流（连续输入仍刷新，最多5次/秒）。旧隐藏编辑器不在输入回路里重新填全文。全局Enter/Esc先检查组字状态，候选确认不会提前提交/取消字幕。

projects/studio_revisions.py 按内容共享不变来源归档，持久化签名不依赖Python引用计数；预览编译键只读必要状态。ASS编译在actor锁外准备键，IPC不搬运无用归档/时间轴DTO。studio_ass_flow.py 只接收当前工程、会话、revision对应的结果；播放器已观察的属性读取本地缓存，异步命令失败不回退为GUI同步等待。

手动保存先提交当前编辑，捕获一致revision，写盘在线程中按既有写锁排在较早自动保存之后。Qt嵌套事件循环显示等待状态，成功回执同时核对会话、工程、undo位置和保存代数；重入/切换受保护。大量数据快照、Python GC与绘制仍可能造成长尾，不把后台写盘等同于GUI无阻塞。

projects/editor_recovery.py 每5秒安排独立私有草稿，等待对应一致自动保存副本；确认、取消和切换撤销lease，迟到写入不能复活草稿。恢复先检查工程/字幕/原文归属，再填编辑框，不自动提交。草稿发现、诊断ZIP导出沿用“复制诊断信息”入口。时间间隔另加快照、排队和I/O，不保证最多丢5秒。

diagnostics/editor_diagnostics.py 使用2048队列与有界事件文件；GUI停顿由独立watchdog取栈。默认记录技术字段，排除字幕正文与私人路径；dump独立勾选。退出判断既查创建时间也查进程是否仍运行，单有PID/未正常结束不能归因于mpv。具体约定见[ADR 0138](../adr/0138-subtitle-revisions-drafts-and-diagnostics.md)。

## 2026-10-20：字幕独立回读与只读救援

SRT 原先把正文末尾换行当成格式分隔，也会把正文空行后的数字误认成下一条。现在 `exports/srt_codec.py` 仅统一换行编码，以完整序号＋时间戳头识别边界；解析器不接收 expected，写出后仍独立比较来源与读回的条数、时间、正文、序号／结构及说话人归属。完整标头出现在正文中的歧义明确失败，保留原档。

普通导出深复制最后提交的工程，按当前序列、可见说话人、语言层计算视图。规范化之前消费 `projects/subtitle_consistency.py`，避免旧 `validate()` 的 int／str／引用清理掩盖错误。人工文字与原 ASR 不同不算损坏；过期字级资料只告警，可信句级 SRT 仍可输出，JSON 明示不可用并省略失效 word_timing。

`exports/subtitle_rescue.py` 读取完整保存工程／自动保存或本应用字幕 JSON，沿用 `projected_cues(domain="timeline")`；不启动播放器、识别或云端请求。它明确包含隐藏和空轨，序列外原稿列在清单并保留原样输入副本。每次创建新目录，先校验所有候选再发布；磁盘部分失败列出成功与未发布文件。

`SubtitleExportDialog` 展示具体说话人、序号和失败原因，详情含 cue ID、预期／实际与各项比较。详情只在本机，复制需要点击。选项区可滚动，错误摘要及详情入口留在底部，防止缩放／小屏把错误挤掉。实现规则见 [ADR 0137](../adr/0137-srt-readback-and-subtitle-rescue.md)，测试包与限制见[交付说明](../../releases/subtitle-rescue-20261020/README.zh-CN.md)。

2026-10-18：系统时间播放修正已进入本机日常 `daily-20261018-preview-clock`。冻结程序持续倍速回归通过，首次加载的约 0.18 秒瞬时字幕峰值仍未达严格门槛，见[交付计划](../exec-plans/completed/2026-10-18-preview-clock-daily-delivery.md)。

## 2026-10-18：成片视频时长不得由音频或容器代替

`export_validation.validate_output` 仍检查流元数据、帧数和完整解码；随后复用已有 `export_bitrate_measurements` 的视频数据包测量，若其可靠实际时长与工程范围相差超过 `max(50ms, 2/输出或流帧率)`，在 `publish_output` 之前失败。MKV 缺少 `stream.duration` / `nb_frames` 时，音频可以把 `format.duration` 撑长，单看容器时长不构成视频时钟证明。

这个检查不增加一次扫描，不要求音频与视频同长；合法短音频、VFR 和显式 0.5×/2×保留。数据包测量不可用时继续保留原有“未知”统计语义，不伪造准确时长。它检测实际视频时间轴缩短，不能单凭元数据检测内容已被加速后再补帧的情况。三条导出路线共享验证入口，失败没有最终文件或成功收据；实际窗口故障注入证据见[计划](../exec-plans/active/2026-10-18-language-bilingual-export-sync.md)。

## 2026-10-18：视频不再按显示刷新率改变播放速度

Windows mpv 继续负责视频和观察时间，PCM 端点继续独占声音。启动参数改为 `--video-sync=audio --aid=no`，其中 `audio` 在 mpv 内部没有音频时使用系统时间；它不会把显示刷新率当作实际内容速度。原 `display-resample` 在显示报告错误时可令画面与字幕约 2×、声音仍 1×，而 `speed` 属性仍报 1。字幕、播放头和片段映射沿用原共享时钟，播放就绪与音频尾段交接不变。具体决定和受控复现边界见 [ADR 0131](../adr/0131-preview-video-timing-with-external-audio.md)。

2026-10-17 后续：翻译修复与日志已进入本机日常 `daily-20261017-translation-logs`。冻结程序从正常入口通过 91 条失败→重试成功、复制、保存恢复与撤销重做检查。[交付说明](../../releases/local-daily-20261017-translation-logs/README.zh-CN.md)。

## 2026-10-18：双语布局进入实际导出副本

裁切投影的 cue ID 带片段后缀，`bilingual_layout.translation_for_cue` 先取实例译文，再回退 `source_cue_id_of`，显示布局、视觉快照和字幕文件共用此映射；`#tr` 伴随行不会再取一遍原文的译文。

高级导出的 `render`、`compile_composition_data` 与静态图层入口通过 `materialize_display_project` 在作业副本生成同预览的原文/译文 cue、位置及字体覆盖，再分普通、高级和动画路线。副本设回 original 模式避免递归分段或 ASS 编译再生成一次伴随行；原工程和工程格式不变。没有译文的 cue 仍保留原文。

完成页的 `export_subtitle_artifacts` 按工程显示模式生成 SRT/TXT，逐说话人与合并导出一致；ASS 验证对照实际双语行，JSON 继续包含独立原文与译文。工作台显式多语言文件导出仍按所勾选语言层输出。[复现与实际成片](../exec-plans/active/2026-10-18-language-bilingual-export-sync.md)。

## 2026-10-18 凌晨：样式页第二轮（01:35 进日常 `daily-20261018-style-panel-r2`）

- 色块：`StyleColorButton.paintEvent` 整块填色（渐变、半透明棋盘格），1px 边框、悬停强调色，不再画外框和文字；关闭的属性（背景）降到 38% 不透明。外观各行的色块是 `STYLE_FIELD_HEIGHT` 见方（`inline_swatch` 固定尺寸）。
- 背景开关：`page.style_background`（`styleSwitch`）放进 `StylePropertyRow.set_trailing`，原有 `toggled → _style_control_changed` 负责提交；`_background_switched` 只设 `page._background_edited`（让 VisualGraph 面板跟随，见上一轮）。「透明」按钮已删除。
- 阴影编辑区：`QGridLayout`，圆盘 112px 占两行，距离 / 不透明度 / 模糊 / 扩散两行两列；`style_shadow_angle_value` 隐藏但保留（同步与旧测试），挂在行内容下不会成为顶层窗口。
- 行右侧颜色：`StylePropertyRow.paintEvent` 在标题那一行从右向左画 `_tint_colors` 渐变到透明（占行宽 60%），强度按颜色与 `theme.surface` 的明暗差降低；`_refresh_appearance_summaries` 在阴影开启时也传阴影色。
- 文字预览 `style_preview` 隐藏（对象保留，动效预览复制它的阴影 / 发光状态）。
- 字体：`LazyFontComboBox.eventFilter` 按下只聚焦，松开才 `showPopup()`。`preserve_advanced` 分支更新配方 typography 时同时写 `fontWeight` / `fontStyleName` / `fontFile` / `fontFaceIndex`；`font_metadata.resolve_local_face` 的提示改为“{family} 没有 {style} 字重，正在使用它的 {style}（{weight}）”。
- 动效页：`MotionInspector.fit_stack` 读 `sizeHint()` 前对网格与列布局 `invalidate()` + `activate()`。
- 验证：`tests/test_studio_background_toggle.py`；场景 `style-background-grid` 增加色块方形、无说明文字、预览隐藏、阴影网格、行颜色、字体一次点击、动效筛选等检查，状态里记阴影控件值与样式编号。

## 2026-10-17 晚：样式页背景开关与标签网格（23:44 进日常 `daily-20261017-style-grid`）

用户反馈背景开过就关不掉、红改粉仍是红，两个勾选框样子不同，文字不整齐。

- **背景**：“透明”按钮（`style_background_transparent`）切换隐藏的 `style_background` 勾选框后调用 `_style_control_changed` 提交（以前屏蔽信号切换、从未提交）。点“透明”或选背景色会设 `page._background_edited`；`_apply_style` 的 `preserve_advanced` 分支只在有这个标记时用 `caption_design.visual_design_graph.apply_background_to_graph` 改 VisualGraph 的 `panelLayer`（关背景记下原形状到 `params.type`、再开时恢复；新颜色去掉面板自己的 fill / gradient，颜色不变则保留）。标记在载入检查器和提交后清掉。LIVE 与 Remotion 都画 `panelLayer`，不看 `recipe.background`——富阴影把样式变成 VisualGraph 之后，以前背景就停在生成那一刻。
- **已存工程**：`visual_snapshot._materialize_recipe_appearance` 在字幕覆盖值里有 `border_style` 或 `back_color` 时，同样用 `apply_background_to_graph` 让面板跟随解析后的样式；没有显式背景覆盖时面板仍归配方所有（AI 面板不受影响）。
- **网格**：`caption_style/studio_style_widgets.py` 的 `StyleLabelColumn` 管样式页所有左侧标签（`StyleGridLabel`，样式名沿用 `stylePropertyRowTitle`：13px 半粗、次要色）：宽度取最长翻译（40–112px），`setText` 时重算，同时更新属性行标题、行内展开区的左缩进和 `control_indent()` 空格。区块外的标签（应用到、预设）多 `STYLE_ROW_INSET`（13px = 行左边框 3 + 边距 10），右端与区块内标签对齐。`StylePropertyRow` 在行尾有固定宽的 `trailing` 位（阴影 / 发光开关用 `set_trailing`），行内摘要是 `ElidedLabel`（省略号 + 提示全文）。两个勾选框都是 `styleInlineCheck`（13px、次要色）。
- **宽度**：启动时 `design/presentation.prepare_controls` 给数字框 80px、下拉框 180px 最小宽度；字号、字距、预设、位置、边距这些框由 `grid_width()` 标成 `fieldWidth=styleGrid` 跳过它。B / I / U 的紧凑按钮左右内边距在 `studio_qss` 里清零（回到样式表本意的 31px 内容宽）。字体、对齐两个下拉框也用 `grid_width()`：`prepare_controls` 的 360px 上限会让面板变宽时这两行把剩余宽度分到两边、标签右移。预设框是 `ElidedComboBox`（`StudioComboBox` 子类，只改当前项绘制，`displayed_text()` 给测试用）：Qt 的下拉框窄时硬切文字，这里以“…”结尾。
- 验证：`tests/test_studio_background_toggle.py`；打包程序里的真实窗口场景 `style-background-grid`（`acceptance/style_background_grid_audit.py`，驱动 `scripts/verify_style_background_grid_headed.py [--exe]`，用 `subtitle_visibility_trace` 的字幕像素数判断背景是否画出）。

## 2026-10-17 晚：动效目录与动效页重做（源码，未打包）

用户觉得动效页不耐看、不实用，要求参考本地 Aegisub 模板包、剪映/Premiere/DaVinci 常见文字动效和 Film Impact 一类的冲击感补全效果。现在：入场 33、出场 20、循环 13、逐词 15 个（含原有效果）；动效页顶部的阶段条直接显示四个阶段当前选了什么，时长、强度、方向在页上调，卡片按分类筛选，静止时显示该效果最有辨识度的瞬间。Film Impact 是商业插件，没有移植其代码或素材；“电影感”一组是按通用手法自己实现的推进动态模糊、缩放模糊、闪白、对开、立体翻转等。

- `caption_style/motion_catalog.py` 是唯一目录：每个效果的名称、分类、说明、默认时长、是否逐字、错开比例、方向、静止图取样都在这里；`entry_pose` / `exit_pose` 是进度到通道值的纯函数，`loop_apply` 是循环的解析式（`renderer/src/components/TimedText.tsx` 的 `applyLoop` 逐行对应）。旧效果（`soft_fade`、`soft_pop` 等）标为 legacy，仍走原有整句路线，输出不变。
- `letter_motion.choreograph` 在逐词计划之后调用 `_compose_rich`：有新入场/出场或逐字循环时，以逐词单元（有逐词模式时）或逐字单元（没有时，按字平均错开，属于入场美术而非语音时间）为载体，把姿态烘焙进单元关键帧；入场结束后严格回到静止，出场开始前严格静止。逐字单元覆盖全部字符，空格与换行是不动的单元，Remotion 排版不变。整句效果在多单元时按估计的字宽补偿位置，看起来仍是整行一起缩放/翻转。
- 新通道（追加在原 16 个之后，渲染器按名字读取）：`sx` 横向缩放、`skew` 倾斜、`flash` 闪白、`halo` 光晕、`rgb` 色散、`ghost/gx/gy/gs` 拖影、`shine` 斜光位置、`slice` 横向故障切片、`strips` 竖向切片、`door` 对开、`cut`+`reveal` 柔边擦除、`caret` 光标。几何常数（切片、拖影透明度、色散颜色、斜光斜率、擦除羽化）放在 `motion_catalog`，Qt/ASS/TS 共用同一组数。
- 绘制顺序三处一致：光晕、拖影、色散在字下；字身（擦除/切片/对开或原有逐词模式）；闪白、斜光、光标在字上。ASS 用 Dialogue Layer 0/1/2 保证这一顺序（`ass_compiler._dialogue_line(layer=…)`），只有带 `layered` 标记的计划使用；倾斜用 `\fax`，libass 的符号与 Qt/CSS 相反（`FAX_SIGN`），已用实际帧对照。白字上的斜光加了光晕，否则看不见。
- `word_animation.needs_word_plan` 统一判断哪些字幕需要关键帧计划（逐词、循环、新入场/出场）；ASS 导出与渲染冻结快照都用它，之前只认逐词和循环。
- 新效果不进 `builtin_effects()`：那张表会写进每个新工程的 effects，旧版程序读到未知类型可能打不开。动效页通过 `effect_dsl.preset_effect()` 取预设。持久化只多了效果类型和可选字段 `direction`（left/right/up/down）、`stagger`（0–600 ms）。
- 逐词新增 `word_pop`（出声时弹出）、`word_current_pop`（当前词放大变色）、`word_punch`（出声时闪白一击）、`word_ripple`（出声时荡开回声），都只用已有实测区间；缺时间时整句显示。
- 动效页：`motion_inspector_ui.StageBar` 自绘两行（阶段名 + 当前选择），避免被应用主题的按钮高度和标签样式压扁；卡片首次显示时才建预览，所有卡片共用一个帧缓存，按设备像素渲染；静止图取 `signature_progress`（偏离静止最大且仍可读的时刻）。主预览下方有入场/停留/出场时间条。当前字幕是网页主题时，预览改用示例文字并说明主题保留自带动画。
- 已知成本：循环与逐字效果在 ASS 中按输出帧采样，长视频全片使用逐字循环时 ASS 事件数会很多；高级成片不受影响。

## 2026-10-17：逐字动作连续交接

用户反馈七款逐字效果各自跳出、不连贯。`letter_motion.reading_windows` 把不超过 320 ms 的字间空隙接入上一字的视觉读色区间；相邻区间共用调和速度，单调三次插值穿过字边界，不再每字减速到零。超过阈值的语音停顿仍保持。蓝白卡拉 OK 与流星点读共用该轨迹，原始 `spans` 不变。

六款字形入场按相邻语音节拍分配重叠区间，以平滑曲线交接；每字最长 900 ms，短句受句长约束，连续字间提前量最多 420 ms，跨长停顿仍最多 160 ms。退出与无证据整句回退沿用原约定。生成的有限数字帧仍由 Qt、ASS、Remotion 共用；原句时间偏移使截取不重播。卡片改用 16 ms 精确计时器，隐藏时停止。下文较早的固定 160 ms 和逐字独立线性读色描述由本节更新。实际检查及日常交付见[本轮计划](../exec-plans/completed/2026-10-17-continuous-caption-motion-daily.md)。

## 2026-10-17：翻译请求日志与 Gemini 输出截断

翻译失败时，窗口显示原因，保留每批请求、耗时、用量、校验和重试过程；「复制请求日志」复制含字幕 prompt 与模型最终回复的 JSONL。日志位置为用户数据目录的 `logs/subtitle-translation/<日期>-<随机标识>.jsonl`。窗口提醒分享前检查字幕内容；API Key、Bearer、已识别的令牌与思考正文不保留。

`subtitle_rules/subtitle_translation.translate` 通过可选 `event` 回调发布 started/request/response/error/validated/retry/split/cache/finished；纯翻译函数不直接落盘。`subtitle_rules/translation_diagnostics.TranslationLog` 由工作台对话框和 `recognition_translation` 分别创建，逐事件追加；写入失败不丢弃翻译，界面/识别输出会报告。`provider_evidence` 只取调用 trace 的白名单，包含用量、HTTP 状态、结束原因、结构化模式、实际思考参数和有限最终文本预览，不拷贝原始 trace 或思考正文。日志不放进工程，工程 schema 不变。

`providers/llm_adapter._gemini_fast_reasoning` 仅对 Google 官方域名、Gemini 3.x、明确 `enable_thinking=False` 映射 `reasoning_effort=low`（Gemini 3 无法关闭思考；[官方兼容接口](https://ai.google.dev/gemini-api/docs/openai#thinking)）。输出截断后一轮拆批重试预留 4096–8192 Token，不随批次缩小而下降；`provider_service` 不把结构化截断/空回复计入服务熔断，仍保留每批失败。真实 DeepSeek 验证与 Gemini 替身验证分开记录，不能据此认定用户原始失败的唯一根因。

## 2026-10-17：独立动效页、循环与蓝白卡拉 OK

`studio_workspace` 在样式之后增加独立动效页，视频、剪辑助手和素材继续使用命名 tab index。`MotionPanel` / `MotionInspector` 提供入场、出场、循环、逐词四栏；真实 `MotionSample` 卡片悬停或选中时播放。卡片区域自己滚动，外部预览、分类、时长和应用始终留在面板；短窗口收起小预览，为卡片留空间。旧控制字段仅作为已存工程与自定义预设的桥接，不再挤在样式页。入场加载不再顺带改写出场和循环。

`effects` 增加可选 `loop` 段（呼吸、漂浮、摇曳），缺省无循环，仍使用既有工程版本。循环的解析式采样放在临时字词单元上，入场后开始、出场前收拢，时间和强度受界限约束；不把周期展开为无限关键帧，也不提高 VisualGraph 的 64 帧上限。Qt / ASS 共用 `letter_motion.sample`，Remotion 使用相同公式；片段保留原句时钟。整句无词特效也可带循环，旧逐词显示与六款字效可与其组合。

新增 `karaoke_wipe` 与旧离散点亮分开：完整白字作底，强调色默认蓝色，按实测声学区间线性擦入，停顿不推进。白底覆盖只发生在渲染填色层，移除效果恢复原样式。缺少证据的计划只有白字整句，不能为整句捏造卡拉 OK 节奏。ASS 用同一单元帧采样输出蓝色裁片；冻结版本先解冻 transform 再读取旋转，保存/导出与直接工程路径一致。详见 [ADR 0128](../adr/0128-speech-timed-caption-motion.md) 与[本轮计划](../exec-plans/completed/2026-10-17-motion-inspector-karaoke.md)。


## 2026-10-17 傍晚：精选字效的逐词编排

「动效预设库」默认显示六款精选，基础动效、收藏、自定义与旧版分开筛选；卡片悬停使用真正的 `MotionSample`/`SceneRasterizer`，静止时各自展示聚拢、分体、填墨或解构等动作帧，避免六张相同的阅读末帧。应用沿用 `MotionWorkflow` 的作用范围，效果改变不重写外观。新增类型在现有 `effects` 里表达；工程、识别和设置 schema 不变。

- `caption_style/letter_motion.py` 从已有字词区间生成有限数字关键帧；`word_animation` 只在读取时附加 `units`，不持久化，不把视觉提前量当成语音时间。没有区间时生成整句动画，继续保留缺时状态。
- `rendering/letter_motion_live.py` 将固定字形与光晕缓存为小图层（全局 32 MiB 上限，外观/字形/字号/布局参与键），每帧采样位移、透明度、模糊和退出；半字和碎片切自同一完整字形，空心填墨保留轮廓，翻页独立改变纵向比例。`caption_scene` 的连续状态键保证暂停/逆向 seek 不停在旧帧。
- `rendering/letter_motion_ass.py` 将同一数字关键帧展开为有限 ASS 事件。移动裁片使用输出帧率采样和变换后的多边形裁切（无帧率时 30 fps），以有理数保留帧边界，静止相邻段合并，原生整句动效叠加到字词坐标；不需要 Aegisub 或 Lua。ASS 保留既有的单描边/原生外观边界；多层渐变仍由高级成片渲染。
- 同日用户反馈六款雷同后，保留效果 ID，扩展临时数值通道与固定碎片几何。此变化不增加持久化字段。Remotion `TimedText` 同样读数字帧，完整文本占据布局，字词变形不挤动后续文字。渐变放在每个活动字词上，按整行实测字宽与行位置采样，不在带变形子节点的父元素上裁剪渐变。
- 含字形数值动画的高级成片通过 `_composition_browser` 优先使用内置 Headless Shell。冷缓存复查中系统 Chrome 拒绝调试连接，明确指定字体的新字效不依赖系统浏览器；内置浏览器缺失时仍沿用既有系统回退。其他高级字幕的选择规则保持原状。
- 片段与冻结快照携带原句时长和时间偏移；无词时间的整句动效也不能在剪切处重播。参考来源/署名/哈希见 `assets/motion-reference/aegisub-selection.json`，不包含原模板可执行内容。长期约定见 [ADR 0128](../adr/0128-speech-timed-caption-motion.md)。


## 先读这段

这篇解释字幕工作台怎样让编辑、播放、字幕效果和导出保持一致。你在时间轴上移动或删除内容时，视频、声音、字幕和撤销记录需要一起更新；跳转播放位置后，旧画面或旧声音不能继续冒出来。

最近修订集中在视频空隙、成组字幕吸附、相邻字幕修剪、原稿对照和窗口恢复。AI 原稿、当前字幕文字和字幕显示时间分开保存，避免一次编辑毁掉原始依据。检查已经做到哪里、还有什么未确认，请看[当前状态](../PROJECT_STATE.md)。

下方保留精确代码名称和不同日期的实现记录；查陌生词用[白话词表](../GLOSSARY.md)，找其他说明用[文档首页](../README.md)。

## 实现与历次调整

## 2026-10-17（傍晚）审核卡 1：改字建议画成注音式小标签（源码；20:35 进日常 `daily-20261017-review-ruby`）

用户反馈审核卡 1 的“须弥→虚迷 / 须迷”挤在句子里，分不清错字和对照；三个小样中选了“上方注音”，并要求错字和后文稍微隔开。

- 卡 1 有标记时，`ReviewCandidateCard.text_label` 改成 `studio/review_marked_text.ReviewMarkedText`（QLabel 子类，仍吃卡片样式表的字体与颜色，`text()` 是纯文字字幕）。它自己排版、绘制、命中：句子逐字/逐词排行，`model` / `glossary` 标记是一个不拆开的块，黄底（`warning_soft`）+ 下划线（`warning`），两边各留 `MARK_GAP`（3 px）；所在行上方留一条小标签带，每种写法一个强调色小标签（最多 `MAX_SHOWN`=2 个，其余收进“+n”）。小标签居中对齐原字，碰到邻居往右让、碰到右边往左推；还放不下依次降为“1 个 + n”、缩短文字、只留“…”。离开原字时画一条细线。`pronoun` 不加小标签，保持强调色下划线。
- 字幕自带的 `\n` 画成淡色“↵”留在同一行（审核区高度固定为 `REVIEW_DOCK_ROW_HEIGHT` = 92 px，两条小标签带会被裁掉）；卡片太窄时才折行。卡 1 有标记时正文与来源行间距 3 px、上限 168 px，单行正好 92 px。
- 命中：`hit_at(point)` 返回 `(标记, 选项)`，选项是写法序号、`MORE`（“+n”）或 `BASE`（原字）。卡片 `_hit_at` / `_mark_at`（任一部分都算这个标记）沿用按下记住、在同一处松开才生效：小标签 → `suggestion_activated(标记, 序号)`；“+n”或多写法的原字 → `suggestion_menu_requested`；单写法原字与他/她 → `suggestion_activated(标记, 0)`；其他位置 → `clicked`（采用整条）。`chip_rects()` 给测试与验收取位置。
- 提示：`_mark_tip(标记, 选项)` 对单个小标签写出它自己的来源。`tr(source, **arguments)` 的第一个参数名是 `source`，带 `{source}` 占位的两个模板改为 `translate(模板).format(...)`（以前每次悬停都 `TypeError`，提示出不来）。
- 验证：`tests/test_review_click_fix.py`（每个小标签点中自己、+n 出选单、窄卡不重叠不出界、换行不另起一行）；真实窗口截图驱动在 `tmp/review-ruby-20261017/visual_driver.py`；原有场景 `review-click-fix` 不改即可通过（它按强调色像素找标记，小标签和他/她都是强调色）。

## 2026-10-17：按语音显示字幕与明确范围的动效操作（源码，未打包）

操作（已由同日独立面板更新）：工具面板 → 动效。先选作用范围（当前、已选、当前说话人或全部），再选整句/逐词出现/卡拉 OK/当前词高亮；需要时另选整句入退场。小预览使用当前字幕，按「应用到 N 条字幕」写入，再按「播放本条」听看正式画面。动效预设库先选择再应用，沿用主面板范围。SRT 本身不能携带这些动画，观看动态效果请导出 ASS 或压制视频。

- `caption_style/word_animation.py` 复用 `recognition/cue_word_alignment.cue_words` 的实测时间，中文按现有字/词块、连续拉丁字母合成单词；标点和换行跟随相邻词，整行布局固定。没有可信证据、完全改过的文本或无法匹配的文字保持整句，不按时长均分。显示计划是临时快照，识别证据与工程版本不变。
- `motion_application.motion_command` 只修改目标 cue 的效果引用，以内容摘要产生不可变 effect ID；`SetCuesPresentationCommand` 保持每条 style、recipe、位置、覆写与时间，整次操作一步撤销。`motion_override` 标识用户明确改过整句入退场；单改逐词模式不会抹掉已有编排。
- `MotionWorkflow` 将选择保留为草稿，显示作用条数与缺时间条数，按应用才提交。范围与外观面板分开。Motion Library 修正为 `MotionBrowserDialog(page.window())`；常用 9 项使用真正的字词/动效采样，悬停播放；自定义 nativeEffect 保留参数；旧版复杂动效单独保留在「旧版动效」。网页主题跳过并显示数量，避免破坏主题自带动画。
- `VisualCueSnapshot.word_animation` 向 CaptionScene、ASS 与 Remotion 传同一时间计划；`native_motion_graph` 把 cue.effect_id 的整句动效接到实际画面，以采样曲线对应 ASS 缓动。CaptionScene 按字词状态缓存字形，入退场仍逐帧采样；`TimedText` 在 Remotion 中隐藏尚未显示的词而保留排版，文字填色层独立高亮。
- 截取导出用原 cue 的时间偏移：原生 ASS 段保存临时 `_word_animation_plans`，Remotion 接收 `localOffsetMs` 与原句时长。冻结 ASS revision 仅捕获真正用于旧预览的 cue 计划，独立字幕不重复对整工程做对齐。TrustedSubtitle 输出时将参考画布像素换算到实际宽度，Graph/HTML 由各自渲染器换算。
- 验证入口 `scripts/verify_word_motion_headed.py`（独立数据、私有 Windows 桌面），`--render` 生成完整与局部成片。具体证据和限制见[完成计划](../exec-plans/completed/2026-10-17-word-captions-motion-workflow.md)、[ADR 0128](../adr/0128-speech-timed-caption-motion.md)。

## 2026-10-17 本机 MCP：Claude Desktop 开着时不写它的配置、Claude Code 一键写入、术语库工具（源码，未打包；决定 0126）

用户影响：10 月 16 日深夜写进 Claude Desktop 的连接几分钟后就没了——Claude 运行时只用它启动时读到的设置，改自己的设置时把整份配置写回去。现在设置页先看 Claude 是否在运行，在运行就说明原因、请你先完全退出再写入；写入后立即核对，之后被覆盖会明说“被 Claude 覆盖了”。可以一键写入 Claude Code 的用户配置。另外在设置里单独允许后，外部 AI 能列出术语库、搜索词条、提出新增/修改/删除映射，你在兔白里点“批准并保存”才写入。

- **客户端配置**（`local_mcp/mcp_clients.py`）：`claude_desktop_started_at` 用 Windows 进程快照（`CreateToolhelp32Snapshot` + `QueryFullProcessImageNameW` + `GetProcessTimes`，约 20 ms；其他平台 psutil）只认 `WindowsApps\Claude_*`、`AnthropicClaude` 下的 `claude.exe`，排除 `…\claude-code\<版本>\`；拿不到返回 None（不阻止）。`write_entry(location, command, args, client)` 写后读回，不一致抛 `ConfigError`，成功后在 `<数据目录>/mcp/clients.json` 记 `{client: {path, written_at}}`；`entry_state` 在条目缺失而记录指向同一文件时返回 `lost`；`remove_entry` 清记录。`claude_code_location()` = `~/.claude.json`（或 `CLAUDE_CONFIG_DIR`），条目带 `"type": "stdio"`。`config_lines` 产生两种客户端的配置状态行（含“写入前就已打开”“打开时已读到”“正在运行要先退出”）。
- **设置页**（`app/application_settings_ui.py` `_build_mcp_page`）：新开关“允许查看和修改术语库”（`mcp.allow_glossary`）；Claude Code 也有写入/移除按钮；步骤改为先退出再写入，随状态每秒刷新；Claude 是否运行最多 3 秒查一次，点写入时重查，运行中弹出说明且不写。
- **术语库工具**（`local_mcp/mcp_glossary.py`，经 `mcp_bridge` 的 `op_list_glossaries` / `op_search_glossary` / `op_preview_glossary_changes`）：读用 `subtitle_core._learned_term_payload_view` 与 `glossary_catalog`；预览按库当前内容模拟每一步（精确行、已确认别名冲突、`add_learned_mapping` 会保留的已有写法、`clean_subtitle_text` 清理后的写法），计划绑定该库条目的 JSON 摘要（`scope.digest`），套用前重算，不同即 `stale`。批准后 `apply_changes` 依次调用 `add_learned_mapping(origin="外部 AI")` / `edit_learned_mapping(origin=None)` / `delete_learned_mappings`，第一个拒绝即停；结果在 `plan.results`。`undo_plan` 对术语库计划直接拒绝。套用后调用术语库页的 `_notify_library_changed()` 与 `refresh_current_game()`。权限：读要 `allow_glossary`，预览与套用还要 `allow_edits`；不受工程授权范围限制。
- **批准对话框**（`mcp_approval.py`）：术语库计划标题“外部 AI 请求修改术语库”，按钮“批准并保存”，每条显示原行的来源与理由、别名替换警告与热词长度警告，全部纯文本。
- **stdio**（`mcp_stdio.py`）：工具 15 → 18；`preview_glossary_changes` 的说明写明确认的别名会按字面替换所有出现处。

## 2026-10-16（深夜）AI 功能保护数学公式；术语库「给 AI 的说明」（源码，未打包；决定 0124 第 7、8 条）

- **用户看到的**：工程开了数学公式后，AI 校对、AI 清理、字幕翻译不会改坏 `$…$` 公式（AI 改坏了，那一条就不采用），AI 断句不会切进公式。术语库页标题行多一个「给 AI 的说明」按钮：写一段给 AI 的话（可插入“数学 / 理科科普”“游戏实况”范例），AI 校对用这个库时会带上，按钮上标出“（已写）”。
- **实现**：`subtitle_rules/math_text.py` 的 `mask_formulas` / `unmask_formulas`（`⟦Fn⟧` 占位符，`clean_subtitle_text` 删不掉）与 `FORMULA_RULE`；`glossary/studio_glossary_service.preview_glossary_correction` 进出占位符、跳过落在公式里的疑似词与本地候选，`studio_glossary_review.recover_review_edits` 拒收碰到占位符的修改；`studio/studio_text_tools.request_text_cleanup`（`_unmask_cleanup_payload`）；`subtitle_rules/sentence_refine._refine_cues`（`_cuts_a_formula`）；`subtitle_rules/subtitle_translation`（`TranslationSource.math_formulas`、`build_messages(math=)`、`_restore_formulas`）。说明：`subtitle_core.set_learned_content_note` / `learned_content_note`（条目 `ai_note`），`glossary/terminology.snapshot_glossaries` 放进 `profile_json._ai_note`，`library_ai_note` / `glossary_ai_notes` 读取；`subtitle_rules/polishing.call_correction_api` 在有占位符时加 `FORMULA_RULE`、有说明时加 `USER_GLOSSARY_NOTES_RULE` 与各库说明；界面在 `glossary/main_ui_glossary.TermLibraryDialog.edit_ai_note`。
- **测试与实机检查**：`tests/test_math_ai_protection.py`；`scripts/verify_math_ai_headed.py`（场景 `math-ai`，私有桌面、隔离数据、本机替身 AI 服务，记录并检查 AI 实际收到的请求）。

## 2026-10-16（晚）字幕里的数学公式：转成 Unicode 文字一级（源码，未打包；决定 0124）

- **用户看到的**：工作台「标点」菜单最下面多一个可勾选项「数学公式：$…$ 显示为数学符号」，默认不勾，每个工程各自记住；切换是一步可撤销的操作。勾上后，字幕里用 `$…$` 写的 LaTeX（`$\int_0^1 x^2\,dx$`）在预览、压制成片和所有字幕导出里显示成 `∫₀¹ x² dx`；文稿（字幕列表和编辑框）仍是原文。分数横写成 `1/3`，求和写成 `∑(n = 1…∞)`；转不了的公式（拼错的命令、矩阵）原样显示。`$5 和 $10` 这种价钱不会被当成公式；`\$` 是美元符号。功能搜索里搜“公式”能找到。
- **实现**：`subtitle_rules/math_text.py`（不碰 Qt）：`math_spans` 按 Markdown 规则找公式，`formula_to_unicode` 用 pylatexenc 2.11 的解析器与符号表、在 token 上自己转上下标、分数、根号、二项式、带上下限的运算符，结果里的空格换成不换行空格；`convert` 同时给出逐字符位置对照。`subtitle_rules/punctuation_style.py` 的 `style_text(…, math=, convert_math=)`、`style_cues`、`style_cues_for_state`、`style_translation(s)` 先做标点（公式受保护）再转公式；`styling_active(state)` 让预览的 ASS 编译在只开公式时也走这一层。开关 `studio_state["math_formulas"]`，命令 `studio/studio_punctuation.SetMathFormulasCommand`、`apply_math_formulas`。导出快照（`export_timeline.export_project_snapshot`）与预览播放缓存（`caption_playback_cache`）用 `mark_cues_styled` 标记已套过样式，避免第二次“不加标点”删掉公式里的逗号。`caption_text_layout.wrap_caption_text` 不在不换行空格处断行。JSON 导出 `text` 为转换后、`original_text` 为原文，另加 `"math_formulas": true`。
- **测试与实机检查**：`tests/test_math_formulas.py`；`scripts/verify_math_formulas_headed.py`（场景 `math-formulas`，私有桌面、隔离数据、合成视频）。来源：[GitHub issue #4](https://github.com/NOTBAD314/2ByteASR/issues/4)、[计划](../exec-plans/active/2026-10-16-subtitle-math-formulas.md)、[决定 0124](../adr/0124-math-formulas-in-captions.md)。

## 2026-10-16 封面编辑器「边框吸附」（社区 PR #5；源码，未打包）

- **用户看到的**：封面编辑器底部缩放按钮旁多一个「边框吸附：关闭／开启」开关，默认关闭，只在本次窗口有效（不写设置、不改 `.2bytecover`）。开启后拖动**单张未锁定图片**，外框离画布某边 8 个屏幕像素以内就贴齐，拖离超过 12 像素才脱开；按住 Alt 暂停吸附；比画布大的图片也能贴齐到负坐标。贴齐时沿那条边画虚线，只画在视图前景，不进 PNG/JPEG/PSD。
- **实现**：`cover/cover_snap/geometry.py` 的 `snap_axis` 是纯计算（阈值按视图缩放换算）；`cover/cover_snap/qt.py` 的 `EdgeSnapController` 管按钮、手势开始/结束、Alt 与辅助线，`install(view, controls)` 接入、`detach()` 拆除。宿主 `cover_canvas.CoverView.drag_constraint`（默认 `None`）在 `LayerItem.itemChange(ItemPositionChange)` 修正位置，鼠标按下/放开/失焦时清除；`cover_editor` 可选载入，模块缺失时回到原拖动。一次拖动仍只记一步撤销；文字、多选、缩放手柄、键盘微调、数值输入都不吸附。
- **测试与试用**：`tests/test_cover_snap_geometry.py`、`tests/test_cover_snap_qt.py`；`python scripts/preview_cover_snap.py` 用隔离数据打开真实编辑器。来源：[PR #5](https://github.com/NOTBAD314/2ByteASR/pull/5)、[本轮计划](../exec-plans/completed/2026-10-16-pr5-cover-edge-snap.md)。

## 2026-10-15（夜）审核卡 1 点字改错、他/她、手改自动记入词库、成片预览清晰（源码，未打包）

- **审核卡 1 的可点标记**：`subtitle_rules/review_suggestions.review_suggestions(current, candidates, resolver=, pronouns=)` 给出当前字幕上的标记（纯函数，不碰 Qt）：其他路识别与当前字幕的局部差异（`model`，同一处几种写法合成一个标记、按支持来源多少排序；相似度 < 0.5 的候选算整句重写，不拆碎；只差标点/空白的不算）、当前词库已确认别名（`glossary`，`TermResolver` 命中 alias → canonical）、他/她/它（`pronoun`，中文工程才有）；重叠时依次让位。`studio_review_ui._review_suggestions_for` 只把标记交给卡 1（`ReviewCandidateCard(..., suggestions=)`）；候选一致只显示横幅时，若有标记也补出卡 1。卡片用与 QLabel 相同排版的 `QTextDocument` 镜像做 `anchorAt` 命中（`_mark_at`；label 设 `WA_TransparentForMouseEvents`），按在标记上松开才生效，不会顺带“采用整张卡”；一处多种写法或右键出选单。应用走 `cue_controller.set_text(..., USER_EDIT)`（普通可撤销编辑，不算审完、不跳下一条，会进入手改学习）。审核快捷键 P（`review_flip_pronoun`）用 `pronouns.flip_pronouns` 整条切换人称。样式：原字用与其他卡差异相同的黄色底，建议字是实心强调色小标签（实机发现锚点里的删除线不画、`accent_soft` 底在选中卡上看不见）。
- **他/她/它**：`subtitle_rules/pronouns.py`（`pronoun_positions` 跳过其他、吉他、他人等；`is_pronoun_swap`；`pronoun_swap_in_context`）。手改学习 `extract_term_replacements` 不再把人称切换当成词。
- **手改自动记入词库**：`glossary/glossary_autosave.py` 决定能不能写、写到哪；`studio/studio_glossary_autosave.py` 在学习记录之后调用（`StudioCueController.commit_manual_term_learning` 与查找替换的 `learning_meta` 路径），按证据 token 记下本次新加的行，撤销时 `GlossaryLearningStore.revert_evidence_tokens` 给出被撤销的 token，`forget` 删掉这些行（规范名那一行只在没有别的别名指向它时删）。只写像名字的修正：修好的文字覆盖某个套用词库的规范名 → 误写成为它的别名，写进拥有这个词的词库；否则新名字要在词边界上、两端不是虚词/代词/介词、误写里没有虚词、至少 3 个汉字（查找替换为 2 个），且误写不是普通词语、改后不含普通非名词词语。套用多个词库又找不到拥有者时不猜，留在“学到的词”并提示。写入用已有的 `add_learned_mapping`，来源 `Studio 手动修改（自动记入）`，学习候选标为 `auto_saved`。
- **成片预览**：`export_validation.validate_output` 截取的完成页海报保持成片分辨率（最宽 3840，lanczos，`-q:v 2`），以前缩成 640 宽再拉大；`export_success.ResultPreview` 按设备像素缓存一张面积平均缩放的副本再画（`_device_pixmap`）。
- 实机检查：`scripts/verify_review_click_fix_headed.py --output tmp/<新目录> [--exe …]`（场景 `review-click-fix`，私有桌面、隔离数据、真实媒体与词库）。

## 2026-10-15 审核重听只播本条、审核条固定高度、无边框主窗口回到屏幕内（源码，未打包；决定 0121）

- **审核重听**（`studio_review_ui._play_review_context`，空格与「重听」）：时间窗由 `studio_review.review_playback_window` 给出——本条开始前 250 ms 起播，停在本条结束后 300 ms，但不超过“本条结束后第一条字幕的开始 − 20 ms”（在本条中途开始的重叠说话人不算）。时间取 `ProjectStateRuntime.view_cue`（时间轴时间；`_cue_lookup` 在剪辑工程里给的是源字幕）并经工作台 `_seek`，剪辑工程定位正确。停止看媒体时间：每次播放头更新（`_apply_project_playhead_frame` → `_review_playback_tick`）检查，离停止点不到 40 ms 墙钟（按当前倍速换算）时用精确定时器收尾；另有按倍速换算的墙钟兜底，仍在前进就顺延。
- **重听期间选中条目不跟时钟**：`page._review_playback`（`ReviewPlayback`）存在时 `StudioCueController.sync_playhead_target` 只记下观察到的目标、不改选中；停下后变为 `finished`，继续保持，直到用户离开：工作台 `_seek`（重听自己的起播 seek 除外）、传输条播放/暂停、播放头离开重听区间（`start-1 … stop+250`）、进出审核模式、关闭工程。因为观察值一直在记，解除时不会跳到停下处的另一条。
- **审核条固定高度**：候选区放进固定 92 px 的滚动区（`studio_workspace.REVIEW_DOCK_ROW_HEIGHT`），宽度够时 3–4 张候选卡一行（每张至少约 260 px），放不下的上下滚动；视频区高度不再随每条字幕的候选数变化（此前审核条 125/163/255 px 来回变，视频与字幕层每切一条都重新排版）。同一条字幕、同样列数时不重建卡片（`_review_cards_signature`），窗口改宽只在列数变化时重排。
- **主窗口**（决定 0121）：`MainWindow` 加 `WindowSystemMenuHint | WindowMinMaxButtonsHint`；`window_constraints.special_geometry_broken` / `place_on_screen` 修好被系统移到别的屏、没铺满或跑出屏外的最大化/全屏窗口；最小化前记住所在屏；`begin_title_drag` 让主标题栏与 Studio 工具栏单击不还原、拖动才还原。失败提示框（`CompletionDialog`）详情放进最高 240 px 的滚动区。
- 实机检查：`scripts/verify_review_window_headed.py --output tmp/<新目录> [--exe …]`（场景 `review-window`，私有桌面，本机所有显示器）。
- **拖动与用户放下的位置**（决定 0143，2026-10-22）：`WindowBounds` 在 Windows 的移动/改尺寸循环里（`in_move_size_loop`：`GUI_INMOVESIZE` 或 `_title_drag`）不纠正，结束后再查；进程内一个 `SetWinEventHook(MOVESIZESTART…END)` 通过 `move_size_event` 记下用户拖过，结束后保存 HWND 位置。窗口还在这个位置时 `constrain(user_placed=True)` 只要求标题栏顶端 160×40（`TITLE_REACH`，`title_reachable`）落在某块屏上；其他移动和 `within_parent` 对话框仍整个放进边界。实机检查：`scripts/verify_window_drag_headed.py`（场景 `window-drag`，模型工坊页面）。
- **工作台分隔条**（2026-10-22，用户回报 1080p 拖不动、视频慢一拍）：`workspace_splitter`（视频区 / 时间轴）与左右两条一样实时（`setOpaqueResize(True)`；2026-08 P6.1 的橡皮筋让视频松手后才变）。最小尺寸：时间轴字幕区按 1 行计（`_sync_track_minimum_height`，行会滚动），外框不设固定下限，由工具栏布局 `SetMinimumSize` 求和；字幕列表 `cueListPanel` 内放无边框滚动区 `cueListScroll`（面板仍是分隔条子控件）；`MpvCanvas` 最小高 120，视频列外框不写死最小高（按画面 + 审核条实际内容，审核条不再被压到候选卡上）；审核条的摘要、原因、图例用 `design.elided_label.ElidedLabel`；窗口矮时 `_apply_default_timeline_height` 让时间轴最多占 45%。每步重排的代价：`themed_icon` 返回带像素缓存的 `_CachedIconEngine`（与 qtawesome 逐像素相同）；波形块按单位振幅缓存、按轨高 `QTransform` 缩放（轨高变化不再重读波形）；页面事件过滤器对视频、工具抽屉、窗口以外控件的 Move/Resize/Show 直接返回。嵌入 mpv 使约 28 个面板成为原生窗口，每步约 26 ms 的固定开销来自这里，未改。实机检查：`scripts/verify_studio_splitter_headed.py`（场景 `studio-splitter`，审核模式，三位说话人，1536×824 与 1920 宽；量可动范围、拖动是否到位与跟随、每步耗时、mpv 窗口与画面是否与新尺寸一致）。

## 2026-10-14（下午）「匹配文稿」、工具栏与传输条细节（日常 r10；决定 0116）

- 「匹配文稿」（`studio_script_match.py`）：用户的行 + `script_match.tokens_from_project`（每条字幕当前的字词时间；未实测的字幕只给“估算标记”）→ `script_match.match_script` → `MatchScriptCommand`（`ReplaceCuesCommand` 子类）一步替换全部字幕，同时写入新字幕的 `caption_timeline` 回执（字词、`script_match` 小节）与“有问题”状态；撤销整份恢复回执与状态。入口在工具栏（窄窗口时进 ••• 菜单，工程库隐藏）。
- 工具栏：「标点」走 `button_role('secondary')`，菜单箭头居中靠右；「压制成片」改为同一按钮族、橙色文字与 `fa5s.file-video` 图标；••• 不再画箭头。
- 传输条：播放圆 32 px、图标 16 px（播放三角略右移以视觉居中），外框上下 6 px；时间码与倍速框 30 px。保存帧按钮（`MenuButtonPopup`）右侧内边距等于下拉区宽度，图标不再压到分隔线。
- 准备工作台失败时卡片按换行后的文字重算高度（`StudioReadiness._fit_card`），错误不再叠在步骤上；失败阶段名不再带“· 0.0s”。


## 2026-10-13（夜）标点样式、快捷键注册表、首页下一步与范例工程、MCP 连接（源码，未打包）

用户影响：同一份字幕可以在“保留原文 / 添加标点 / 不加标点”之间切换，预览、工作台画面与所有导出一致，文稿不变；所有页面的快捷键在一处设置，改了立即生效，冲突会说出另一个功能；新用户首页有“现在先做什么”和不需要模型的范例工程；外部 AI 连接前先说明数据去向，可以一键写入 Claude Desktop 配置，并看到是否真的连上。决定见 [0111](../adr/0111-onboarding-display-punctuation-shortcut-registry-mcp-connection.md)，证据见[本轮计划](../exec-plans/active/2026-10-13-onboarding-settings-convenience.md)。

- **标点样式**（`punctuation_style.py`、`studio_punctuation.py`）：工程可选键 `studio_state.punctuation = {mode, version}`，缺键 = `original`。所有出口经同一转换：`bilingual_layout.project_display_cues`（预览与 ASS）、`ass_compiler.compile_ass_revision`、`studio_subtitle_export._export_view_cues`（SRT/TXT/JSON，JSON 另存 `original_text` 与 `punctuation`）、`export_language_layers`（`none` 也去掉译文标点）、`export_timeline.export_project_snapshot`、`visual_snapshot.build_visual_cue_snapshot`、MCP 读取（`display_text`）。`style_text` 返回文字与字符映射；保护小数/百分比/时间、负数、版本号、缩写与撇号、网址邮箱、词内符号、C++/C#、`generation_metadata` 里的词库写法。切换是 `SetPunctuationStyleCommand`（一步撤销，脏域 NATIVE_SUBTITLE|ADVANCED_PREVIEW|TIMELINE_PIXELS|AUTOSAVE）；写进文稿是 `WritePunctuationCommand`（包在 `ApplySafeFixesCommand` 里，保留字词回执）。工具栏“标点”按钮的菜单含三种样式、“预览三种效果…”和“把当前效果写进文稿…”。新任务默认 `switches.subtitle_punctuation`，`pipeline_runtime` 写进 `generation_metadata.subtitle_punctuation`，`create_studio_outputs` 只在 add/none 时写工程键。
- **快捷键注册表**（`shortcut_registry.py`）：`ShortcutAction(id, label, default, scope, category, note)`，作用范围 studio / studio.review / home / proofread / app。`platform_defaults`（Mac：替换 Shift-Command-F、重做 Shift-Command-Z）、`normalize`（Enter→Return、单一组合）、`conflicts`/`blocking_conflicts`（`scopes_overlap` 判断同一情境）、`reserved_reason`（系统保留组合）、`load_values`（历史迁移；新默认键与用户自订键相同时留空并报告）、`save_values`（合并写 Studio 设置文件 `shortcuts` 并通知订阅者）、`keep_keys`（让 QShortcut/QAction 跟随注册表）、导入导出格式 `2byteasr-shortcuts`。Studio 的 `STUDIO_COMMANDS` 由它派生；`_dispatch_shortcut_sequence` 先查审核模式按键，情境命令（E、Ctrl+A、样式复制粘贴等）可以拒绝本次按键交给下一层；原生过滤器认 Alt、放过 Win 键组合、`_native_keys_blocked` 时不拦。`ShortcutSettingsPanel` 在 Studio 抽屉与应用设置“快捷键”页共用（搜索、范围筛选、单项默认/解除、冲突提示与“保留刚改的”、全部恢复、导入导出、不可自订手势清单）。首页（`ui._bind_home_shortcuts`）、词库校对、界面缩放都经 `keep_keys`。
- **快捷键设置页（2026-10-17 重做）**：`ShortcutSettingsPanel` 是一个 `QScrollArea`（`list_view`）里的分组列表，组按 `CATEGORY_ORDER`，组头写范围与项数；`_ShortcutRow`（`QFrame#shortcutRow`）= 名字 + 状态行（改过写默认键、冲突写对方、否则写 `note`）+ `ShortcutKeyField` + 恢复默认（只在改过时显示）+ 清空（只在指针在这一行或有焦点时显示）。`ShortcutKeyField` 继承 `QKeySequenceEdit`（一个组合），藏起自带的输入框，自己画键帽（`key_caps`：方向键画箭头，macOS 修饰键画符号）；Esc 取消、Tab 移到下一项，录完把焦点交回面板，不会接着录。冲突：两行标红 + 顶部 `banner`（`show_message`，`conflict_label` 与 `resolve_button` 在里面）。面板宽度 < 420 时按键放到名字下面（工作台侧栏最窄 360）。样式表设在 `list_view` 和 `banner` 上（不覆盖侧栏给面板的二级界面样式）。工作台侧栏里的面板顶部有 ×（`close_requested`，2026-10-18），入口按钮开着时再点同样请求关闭；有未保存改动时 `studio_ui._show_shortcut_settings` 先问保存 / 不保存 / 取消。`embedded=True`（应用设置）不建保存 / 取消与 ×，页面不套滚动区，对话框的“保存更改”经 `_save_shortcuts` 保存。新增的工作台命令在 `studio_shortcut_actions.extra_command_callbacks`，首页“打开字幕工作台”与全局“打开应用设置”（挂在主窗口，任何页面都有效）在 `ui._bind_home_shortcuts`。原生按键过滤器多认 `,` `.` 与 Backspace。
- **提示与菜单里的按键（2026-10-17）**：写着按键的提示用 `_tool_button(..., shortcut=命令)` 或 `page._shortcut_tooltip(控件, 模板, 命令)` 登记；模板里 `{key}` 是一个键，多个键用命名占位符（`{video}` / `{audio}`、`{find}` / `{replace}`），命令为 `{占位符: 命令}`。每次改键 `_install_shortcuts` → `_refresh_shortcut_tooltips` 按名单重填，已删的控件移出名单；未绑定写“未绑定”（随界面语言）。菜单文字现场取 `_shortcut_key_text(命令)`。“更多”菜单里的单条字幕命令按属性 `cueMenuCommand` 找（`commandSource` 仍是创建时的模板，验收脚本靠它找缩放与“更多工作区操作”按钮）。时间轴自己的全选键 `WaveformTimeline.select_all_key` 由工作台按 `select_all` 设置，单独使用时是 Ctrl+A。导出页 I / O 与首页开始按钮经 `keep_keys`。`display()` 在 macOS 以外按 PortableText 的英文名写（Return 写 Enter、Meta 写 Win，与 `key_caps` 一致），不用 NativeText：程序装了 Qt 中文翻译后 NativeText 会写成“Ctrl+回车”；macOS 仍用 NativeText。
- **首页下一步与范例**（`onboarding.py`、`sample_project.py`、`feature_search.py`、`diagnostics_report.py`）：`compute_next_step(media_count, facts, state)` 决定卡片（welcome / plan / ready / 不显示）；`probe_facts` 在后台线程检查已装模型、本机硬件、云端设置与 `recognition_choices.plan_options`；`ensure_state` 用 QSettings `onboarding/state` 只判定一次是否全新安装。范例工程放在用户数据 `samples/example-v1`，内置 FFmpeg 生成 24 秒示意影片与 8 条说明字幕（约 2 秒，之后复用）。功能搜索（首页 Ctrl+K）只打开对应位置；诊断信息复制前去掉密钥、令牌、签名参数、用户名与用户文件夹，可编辑，不上传。词库校对首次打开显示检查范围，工程没有词库时可一键沿用首页启用的词库。
- **首次选择与新手教学**（`quick_setup.py`、`home_tour.py`、`guide_steps.py`）：全新安装首页出现后弹一次 `QuickSetupDialog`（只列这台电脑能用的方式；2026-10-21 起云端 MOSS Pro + FireRedASR2 排第一并默认选中，没有可用 NVIDIA 显卡时时间轴换成 Qwen3 对齐，“选好后带我走一遍新手教学”默认勾选，云端方案的时间轴模型在教学结束后才开始下载；卡片动画是 `assets/onboarding/*.webp`，由 `assets/onboarding/source/scenes.html` 经 `scripts/render_onboarding_frames.mjs` / `render_onboarding_scenes.py` 渲染，空闲显示静止图）。之后 `GuidedTour` 按 `tutorial_steps(window, part)` 走（2026-10-15 起分两段；2026-10-21 按“AI 小白”重写：`basic` 13 步，首页→演示结果→导出字幕，每步一句话加一行小字 `note`；主力转写卡打开 MOSS Pro 申请指南（可跳过），字幕时间轴一步说明“时间更准”，AI 一步要求填 API Key（推荐 DeepSeek，没有“下一步”，“稍后再填”可继续，任何地方不再说“不填也能出字幕”）并接着测试连接，翻译一步对着语言行；最后一步「继续学进阶」是大主按钮，`next_part` 在同一个教学层换成 `advanced` 20 步：演示结果→词库校对→工作台；「说明」菜单也能单独进入进阶）：压暗窗口、框住真实控件（也可以是控件的一部分，如时间轴上的一条字幕、校对列表里的一处建议），`TourStep` 可带动作按钮（`advance=True` 的按钮做完才前进）、`ready` 条件（最多等 20 秒，`optional` 步骤不等）、`anim`（2026-10-21 起由 `tour_motion.py` 按当前主题现画：角色卡、工作台时间轴与字幕块、字幕行、按钮等程序自己的样子，用程序的 Font Awesome 图标，界面词跟随界面语言；没有对应场景的名称才用 `assets/onboarding/tutorial/<名>-<dark|light>.webp`）、`interactive`（按键交给 `focus` 指定的控件，外框持续呼吸）、`done`（每 0.12 秒检查，页面切换时立即检查，做完自动下一步）、`click`（框内点击改做演示动作，如「开始生成字幕」→演示结果）与 `page`（「回到教学」时回到该步所在页面）。2026-10-14 晚上起：Windows 上教学层是主窗口所属的透明工具窗口（`Qt.Tool`、无焦点、`WA_TranslucentBackground`），不是子控件——作为子控件时，工作台原生视频画布一出现，Qt 就把它也变成原生子窗口，盖黑视频与字幕并在外框移动时闪烁；macOS 仍用子控件。框内透明并设窗口遮罩，点击直接落到页面；键盘焦点始终在主窗口，应用级事件过滤器只在非交互步骤接管 Enter / ← / → / Esc。换步分三段：`wait`（等页面与目标就绪，目标位置连续 160 毫秒不变）→ `glide`（外框 260 毫秒滑到新位置，气泡隐藏）→ `shown`（气泡在预先算好的位置淡入 170 毫秒）；气泡位置只在这时算一次：全尺寸 / 紧凑 / 去掉动画三档里取离外框最近、不压住外框的位置（子控件方式下还要避开 `avoid` 给的原生窗口），只有正对外框时才画箭头；目标之后再移动则外框与气泡一起平滑移过去。目标所在页面被切走时：有 `done` 的步骤进入 `pending`（教学层整个隐藏，等完成）；目标被页内弹层（`ModalHost`，如模型选择）盖住或没有 `done` 时进入 `away`（只剩底部「教学已暂停 · 回到教学 / 结束教学」小条），回到页面后自动接上。打开窗口的动作（`TourAction.modal`），以及任何用 `exec()` 打开的窗口（`SpringDialog.exec()` 用自己的事件循环和输入守卫，不设 Qt 模态）或 AI 设置窗口，期间教学进入 `dialog`：整个隐藏，窗口关闭后回到同一步。工作台各步进入时先暂停播放。教学用 `sample_project.ensure_tutorial_project()`（每次重建，顺带删掉上次的自动保存），词库校对页的 `ai_stand_in` 在教学期间指向离线替身 `tutorial_ai_preview`（本机词库结果加上“派门→派蒙”两条 AI 建议）。演示数据只用教学工程：`MainWindow._tutorial_add_demo_media` 放入范例影片，`_tutorial_demo_completion` 在范例目录写 SRT 与报告后走正常的 `_handle_result`，但 `_tutorial_demo_result` 期间不记第一次任务、不弹完成提示；`_tutorial_finish` 移除演示素材并回首页。`onboarding/state` 的 `setup_offered` / `tour_done` 保证各只自动出现一次，升级用户不出现。
- **MCP 补强**（`mcp_bridge.py`、`mcp_stdio.py`、`mcp_clients.py`）：字幕行带 `start`/`end`（HH:MM:SS.mmm）；`search`/`get_cues` 按说话人（名字片段或 id）与时间范围筛选并分页；新计划类型 `preview_replace`（字面替换，可限定字幕/说话人/时间，最多 2000 条）与 `preview_punctuation_style`；`export` 支持 `formats`（SRT/ASS/TXT/JSON）、本次 `punctuation` 与 `destination=authorized_folder`（设置 `mcp.export_dir`，拒绝链接，同名编号）。stdio 端把客户端自报的名称附在请求里，启动时发 `hello`；桥接记录 `client`、`client_started_at`、`last_tool_at`。`mcp_clients` 合并写入 Claude Desktop 配置（商店版写包内副本，先备份最多保留 5 份，坏 JSON 不改），生成 Claude Code 的 `claude mcp add` 命令，`connection_lines` 产生“已写入 / 客户端已启动 / 实际已连线”状态。设置页开启前要求确认数据去向（`mcp.acknowledged`）。

## 2026-10-13 主要角色最多 5 条；CTC 句首校正动作

用户影响：主要角色规则改为最多 5 位自动主要角色（单靠说话时长的门槛 30 → 90 秒），20 位说话人的《日常》第 8 话从 10 条主要轨降到 5 条；角色菜单可把上限改为 3 / 5 / 8（一步撤销）。已整理过的工程右键“重新判断主要/次要角色”才按新规则。日语工程右键多了“按 CTC 对齐模型校正日语句首（整个工程）”（需要已安装 CTC 模型，否则灰显并说明）。决定见[0106 修订](../adr/0106-local-mcp-single-writer-and-speaker-role-groups.md)，CTC 细节见[识别架构](recognition.md)。

- `speaker_roles.classify(cap=…)`：规则先选候选，再按 `(peak_count, peak_speech_ms)` 取前 `cap` 位；说话最多者若不在内则替换最后一位；被挤出的标 `note = "over cap"`。状态新增 `cap`；`decide(cap=None)` 沿用工程上次的上限，默认 5。
- `studio_speaker_roles.group_actions` 增“自动主要角色上限”子菜单，`organize(page, cap)` 一步撤销。

## 2026-10-12（深夜）双语缺译文、紧凑双语排版、主要/次要角色分组、本机 MCP

用户影响：双语播放时时间轴有译文、画面却间歇没有译文的问题修好（用户会话日志里 50 个画面 34 个缺译文 → 实际窗口 1×/2×/4× 75 个画面 0 个缺）；原文与译文之间的空隙从约 0.4 em 缩到 0.13 em（新工程首次进入双语即用，旧工程经“双语”菜单“套用紧凑双语排版”一步撤销）；20 位说话人的时间轴可按主要/次要角色整理成 10 条独立轨 + 1 条“次要角色”共享轨，预览不再被挤出窗口；可在设置里开启本机 MCP，让外部 AI 客户端读取并在你批准后修改当前工程。决定见[0106](../adr/0106-local-mcp-single-writer-and-speaker-role-groups.md)，证据见[本轮计划](../exec-plans/active/2026-10-12-roles-bilingual-timing-mcp.md)。

- **缺译文根因**（`caption_scene.py`）：预热（`preheat`/`warm_times`）只用原文字幕组画面，`present` 遇到未准备好的 `<id>#tr` 直接丢弃，而画面缓存键只看原文，先画出的“无译文”画面被反复复用。现在 `scene_items()` 统一给出一组画面需要的全部字幕（双语时含伴随译文）；任何一项未准备好就不画也不缓存，等准备好的回调再呈现。没有用延长字幕或每帧清缓存来掩盖。
- **紧凑排版**（`bilingual_layout.py`，`studio_state.bilingual.layout = "ink_v1"`，`gap_ratio = 0.13`）：原文与译文按实际字形墨迹高度（`visible_glyph_size`，与实时预览定位同一约定）加两层描边、上方一行阴影组成一组，可见间距约 0.13 em；`group_positions`/`group_extra` 计算两行位置与组高。`subtitle_stacking.compute_stack_layout(extra_height=…)` 让多说话人避让把译文行算进组高。没有 `layout` 字段的旧工程保持旧排版；`apply_compact_layout` 一步撤销地套用并重排自动放置的重叠组（手动位置不动）。
- **角色分组**（`speaker_roles.py` 规则与状态、`studio_speaker_roles.py` 命令与菜单）：`studio_state.speaker_roles = {policy, grouped, expanded, auto, manual, rule, counts}`；`SetSpeakerRolesCommand` 一步撤销（TIMELINE_INDEX 触发时间轴重建）。时间轴（`studio_timeline.py`）把“显示行”与“说话人”分开：`_display_rows()` 给出 `speaker` / `group`（收起的共享行）/ `group_header`（展开时的标题行），`_row_layout()` 返回各行矩形，`speaker_rects` 中收起的成员都指向共享行；`_rebuild_speaker_group` 用贪心区间分配给共享行内的台词分子道（最多 4 道），`_cue_band()` 给出某条台词所在子道，绘制、命中、剃刀、合并预览、框选、行内编辑都按子道。`_speaker_at` 在共享行上返回指针下台词的说话人；拖动台词经过共享行时保持它自己的说话人（不会被交给另一位成员）。组头三个按钮：眼睛、锁（作用于全部成员）、展开/收起（展开状态随工程保存，不进撤销）。最小高度最多按 3 行计。轨道菜单与字幕右键菜单有“角色分组”子菜单。新识别工程在 `create_studio_outputs` 里初始化角色；`attach_timeline_result` 只沿用新结果自己的角色。
- **本机 MCP**（`mcp_common.py`、`mcp_bridge.py`、`mcp_approval.py`、`mcp_stdio.py`）：设置页“外部 AI（MCP）”（默认关闭）。开启后 `McpBridge` 用 `QLocalServer`（仅当前用户）+ 内存比对的随机密钥接受请求，所有操作在 GUI 线程针对当前打开的工程：读取（状态、工程列表、分页字幕与译文、搜索、说话人与角色、字词时间来源），`preview_*` 生成绑定工程 id/修订号/范围/摘要的计划，`apply_plan`/`undo_plan` 弹出 `ApprovalDialog`（纯文本显示，Enter 不会批准），只有用户点击才经 `cue_controller.set_text(origin=LLM)`、`set_translation`、`SetSpeakerRolesCommand`、`apply_compact_layout`/`apply_display` 在一个撤销宏里套用；修订号由撤销栈 `indexChanged` 计数。导出走 `export_language_layers`，目标限定工程文件夹下“MCP 导出”，拒绝链接/junction 与范围外路径。撤销授权即关闭监听、删除密钥、作废待批准计划。

## 2026-10-12（晚上）日语字级切分、按需重新对齐、日译中双语

用户影响：日语字幕的剃刀按 Qwen3-ForcedAligner 实测的字词边界切（预览与提交同一份）；改过日文后可右键“重新对齐字词时间（日语）”；工具栏“双语”菜单可切原文 / 中文译文 / 双语、交换上下顺序、设两种语言各自字体字号，并打开“翻译 / 生成双语字幕”；导出可选日文 / 中文 / 同条双行 SRT 与带字级时间的 JSON。决定见[0105](../adr/0105-task-language-forced-alignment-and-bilingual-records.md)，证据见[本轮计划](../exec-plans/active/2026-10-12-japanese-alignment-bilingual-moss.md)。

- **字级证据**：识别交付时每条日语字幕有 `asr_evidence["cue-align:<id>"]`（原文子串 + `start_ms/end_ms` + granularity/basis，原始插槽与后验在 `caption_arbitration.forced_alignment`）。`cue_word_alignment.evidence_tokens` 遇到 `cue_alignment` 行只用它；`_independent_words` 不让这类字幕被“统一估算”行阻挡。剃刀、Q/W、切分、合并、撤销沿用 0101 的路径，不新增平行系统。
- **重新对齐**（`studio_realign.py`）：右键菜单（仅 `project_language == ja`）对选中字幕：`cue_audio_preview.plan_cue_preview` + `preview_command`（与试听、导出相同的音频图，含剪辑与 FLV 内容时钟）取音频，改成 16 kHz 单声道 f32，拼接后一次调用 `asr.run_qwen_aligner_worker`。选中字幕与前后 2 秒内同说话人的相邻字幕按 `cue_forced_alignment.plan_runs` 成段对齐（相邻字幕只作上下文，收据不改），窗口余量不伸进其他说话人；结果按条拆回、换算回工程时间写入被选中字幕的收据 `words/word_base_*`（`word_alignment=exact_token_text`、`acoustic_word_observation=True`、`forced_alignment` 元数据），`RealignWordsCommand` 一步撤销；对齐期间文字被改则丢弃结果。
- **双语版面**（`bilingual_layout.py`）：`studio_state.bilingual = {mode, order, original_scale, translation_scale, translation_font, gap_ratio}`；旧布尔 `bilingual_mode` 仍视为双语（旧比例）。`display_cues` 在双语时为有译文的字幕生成伴随字幕 `<id>#tr`（同时间、同说话人、`effect_id=none`），位置按原文解析样式的锚点与行高计算：下方一行留在锚点，上方一行上移“下方行高＋间距”（顶部对齐时相反）；交换顺序时原文连同特效一起上移。`compile_ass`/`compile_ass_revision` 与 `caption_playback_cache.materialize_caption_project` 都用它；`PlaybackCaptionCache` 准备 X 时一并准备 `X#tr`，`CaptionScene.present` 在双语模式把伴随快照一起画。`SubtitleRenderRevision.compile_key` 带完整双语设置。
- **命令**（`studio_bilingual.py`）：`SetBilingualDisplayCommand`（显示设置，可撤销，提交 NATIVE_SUBTITLE/ADVANCED_PREVIEW 使修订更新）；`ApplyTranslationSnapshotCommand`（整批译文或一次人工修改，一步撤销）。打开工程时 `sync_controls` 只同步按钮，不产生撤销项。时间轴“翻译”轨行内编辑走 `set_manual_translation`（人工记录，AI 不覆盖）。
- **翻译**（`subtitle_translation.py`、`studio_translation_dialog.py`）：记录与状态派生、批次与上下文、校验、缓存（`<用户数据根>/cache/subtitle-translation-cache.json`，上限 2 万条）、取消与只重试失败项；对话框范围“只处理未翻译/失败/需更新”“全部（人工保留）”“选中”，显示服务与模型、费用与“只发文字”说明；未配置服务时不能开始。
- **导出**（`studio_subtitle_export.export_language_layers`）：`{stem}.ja.srt`、`.zh.srt`/`.zh-Hant.srt`、`.bilingual.srt`、`.json`；任一目标已存在则整组改名 `(2)`；缺译文与需更新条数在导出面板写明。视频压制走原 `write_export_ass` → `compile_ass`，所以与预览同一版面。网页主题/Remotion 路线的字幕不画伴随译文（已知限制）。

## 2026-10-12（中午）播放回归：跳转同步、FLV 音频副本、字幕交接、卡顿看门狗

- **播放中跳转等音频**：`MpvCanvas.seek` 在播放（或起播等待）中先 `set_paused(True)` 保持画面（`_seek_hold_active`），跳转后用既有起播门 `set_paused(False)`（`playback_ready` = 音频引擎同一 transport generation 已预缓冲 + 合成层到位）恢复。保持期间页面 `_playback_state_changed` 只同步音频图，不跑暂停副作用（整次 GC、按钮、Q/W 重定位）；`playback_intended` 表示用户意图，切换预览片段（`_apply_project_playhead_frame`、`studio_video_flow` 换源处）与拖动播放头读它，`_toggle_playback` 在保持中视为暂停请求。追踪：`SEEK_HOLD_BEGIN/END`、`PLAYBACK_GATE_WAIT/TIMEOUT`、`AUDIO_SYNC_FORWARD`（仅暂停/换代）、`AUDIO_SYNC_SLOW_ACK`（≥500 ms）、音频进程 `AUDIO_ENDPOINT_SLOW_SYNC`（≥200 ms）。
- **FLV 音频快速定位副本**：`IndexedMediaCache.audio_seek_source(source)` 对直接播放的 `.flv` 后台生成 `audio-seek.mka`（`-map 0:a:0 -c copy -copyts -avoid_negative_ts disabled`），标记 `audio-seek.json` 含生成器版本、原片大小/修改时间、`offset_ms = 原片容器起点 − 副本起点`；`StudioAudioEngine.synchronize` 附带 `decode_source`，音频进程 `build_audio_decode_command`/`build_audio_mix_command` 用副本作 `-i` 并把 `-ss` 平移 `offset_ms`（是否用 `-ss` 仍按原位置判断）。有连续代理时音频读代理，不用副本。
- **AV 同步图**：`scan_timestamp_gaps` 先用 `probe_av_stream_indices` 按编码类型确定视频/音频流，图里存 `stream_indices`；旧图无此字段且有空洞时后台核对一次流顺序，不符就删图与代理重扫。`with_overrides` 保留各流空洞与流序号。
- **字幕交接**：`CaptionScene.present` 在“连续播放 + 同一代次/几何/版本”换到未缓存的下一组时保留旧位图（`CAPTION_SCENE_HELD`，期限 `HOLD_PREVIOUS_MS`=300 ms，连锁保持共用首次过期时刻），新位图一次替换；其它情况仍先撤下（`CAPTION_SCENE_RETIRED`）。空隙只撤一次（`_cleared_token`）。预热窗口按倍率放大（`PREHEAT_AHEAD_WALL_S`=1.5 s 真实时间）且至少含后两个边界，长句期间每 250 ms 补一次；位图缓存 64 MB。
- **时间轴**：`_waveform_envelope_tiles` 按 1024 px 宽、源时间网格对齐的块缓存波形（未解码完的块不缓存），滚动时只平移绘制；`video_filmstrip._nearest_sample` 用按版本重建的有序索引二分查找最近缩略图。
- **界面线程**：同步叠层的 SQLite 租约改由 `overlay_session.lease_overlay_deferred` 在存储线程完成；质检分片按 12 ms 预算；`CueReviewRisk.to_dict` 不再 `asdict` 深拷贝；叠层窗口 `raise_` 只在叠放可能变化时。
- **诊断**：`gui_stall_watchdog`（默认开启，`TWOBYTEASR_STALL_WATCHDOG=0` 关闭）：50 ms 心跳，GUI 线程 ≥250 ms 未回应时采样其 Python 堆栈，结束写 `GUI_STALL`（含恢复后播放状态与待处理请求），≥2 s 先写 `GUI_STALL_ONGOING`，并对 `--wid` 嵌入的 mpv 子窗口做一次 `SendMessageTimeout(WM_NULL)`/`IsHungAppWindow` 探测。`PLAYBACK_HEALTH` 增 `gui_loop`（最近 1 s 事件循环延迟）与 `pending`。音频进程同样装一个，写进 `audio-endpoint-*.log`。
- **影片工具面板**：`studio_workspace._video_transform_panel` 顺序为标题/提示 → 转场属性（`studio_transition_ui.create_inspector`，只在选中转场时显示）→ 运动 → 透明度与叠加 → 绿幕 → `create_default_durations`（“默认转场时长”，默认折叠，标题行显示当前视频/音频值）。运动参数成对的 X/Y 放在网格里，面板太窄时 `_AxisReflow` 把 Y 排到 X 下面。无选取时 `_show_video_transform_placeholders(True)` 让数值框显示“—”（`specialValueText` + 最小值）、下拉不选，全程屏蔽信号；`_video_transform_control_committed` 对未改值的失焦提交不压撤销记录。
- **工程库开启**（候选 EXE：第一次 3.7 → 2.5–2.9 秒、可操作 6.3 → 2.9–3.7 秒，再次 0.81 → 0.15 秒）：首屏直接用 `library-index.json` 画，`_library_records_from_index` 与后台扫描共用同一套合并、过滤、去重规则且不检查文件；是否重建由 `_library_display_signature` 判断（忽略下划线开头的簿记字段与 `status`，加上搜索、排序、列数、卡宽、主题、管理态、语言）；卡宽取滚动区自身宽度 `_library_layout_width`，只有列宽变化时延后 120 ms 确认（`_hub_relayout_timer`）。工程与素材是否在线只在扫描线程检查（`_check_library_presence`），之前显示“正在检查…”，结果就地更新（`_apply_library_presence`）；只建当前视图，滚到底续建（`_library_scrolled`）；封面缓存上限 64 MB；离开工程库后到达的扫描结果只记 `_hub_rebuild_pending`。剩下的首次耗时主要是 Studio 页构造（约 1.2 s）与 110% 缩放下 `protect_studio` 的重新抛光（约 0.45 s），未改。
- **文字空白**：新识别结果在 `pipeline_runtime.normalize_delivered_cue_text`（`complete_media_run` 建工程前一处）统一做 `text_rules.normalize_format_whitespace`；剃刀（`studio_timing.trim_cut_pieces`/`split_texts_at`）与 AI 断句在空格处切时不把空格留给任何一段；AI 校对（`studio_glossary_review.transplant_model_edits`、`diff_occurrences(..., ignore_format_only=True)`）不再把只差空白的结果当建议；质检 `TextQualityRule` 不再把 CJK 之间的单个停顿空格当问题。既有工程不在打开时改写，显式整理仍走 Ctrl+H“文本整理 · 空白整理”。字级对齐按内容字下标，去句尾空格不移动任何字时间。

## 2026-10-12（凌晨）性能审计：大工程打开与编辑、播放日志、存储清理、字级时间

用户影响（冻结 EXE 与上一版日常程序背靠背实测）：10000 条工程打开 16–17 秒 → 5–6 秒，全选撤销 2.4–3.0 → 1.0–1.2 秒；1000 条工程的多选拖动、删除松手后的停顿约减半；播放时主程序 CPU 降约四成（100/1000 条），时间轴每秒重画约 26 → 46 次；`studio-open.log` 不再无限增长，存储页能清理媒体代理；移动过的字幕剃刀不再按旧时间切。证据与改前改后数字见[本轮计划](../exec-plans/active/2026-10-11-performance-audit.md)。

- **播放诊断降频**：`MpvCanvas` 的 MEDIA_CLOCK_POSITION/OWNER 与 POSITION_MUTATION 对稳定节拍（`_STEADY_CLOCK_SOURCES`：heartbeat、visual_tick、cached_video_frame、audio_engine_clock）每秒只写一条；seek、暂停/倍速/属主/换源、倒跳照常全记，倒跳检测仍收每一步样本。`RuntimeTraceWriter` 写满 `TRACE_LOG_MAX_BYTES`（16 MB）把 `studio-open.log` 换成 `studio-open.previous.log`，后者在存储页按 `studio_runtime_trace_legacy` 可清理，正在写的文件仍受保护。
- **编辑提交**：`StudioRevisionStore._frozen_studio_state` 按 `caption_timeline.instances` 每条回执的 marshal 字节复用上次冻结结果（结果与整份 `freeze_json` 相等，测试随机编辑核对），持久化捕获共用同一份；`ClipEditCommand`/`_working_copy` 对 JSON 状态用 `_json_snapshot`。
- **显示尾部规划**：`project_display_tail_plan` 的“独立重叠”只按开始时间扫描实际重叠对（`_verified_overlap_pairs`），证据视图按说话人缓存（`_speaker_view`），每条字幕的字边界只算一次再传给 `project_acoustics`；输出与旧实现逐字节相同（`tests/test_display_tail_scaling.py` 保存旧算法作对照）。
- **加载期 GC**：`playback_gc_budget.hold_full_collections/release_full_collections` 是播放与载入共用的第 2 代回收推迟；`ProjectHeapPolicy` 在 `StudioReadiness.begin` 推迟、就绪/失败/取消时恢复（最长 180 秒），就绪后页面空闲（无按键、未播放）再补一次完整回收。曾试 `gc.freeze()` 冻结载入后的堆：每次完整回收变短但次数约翻倍，1000 条编辑不更快，未采用。
- **时间轴重画**：字幕循环内每次重画只算一次常量（`to_x` 与 `_time_to_x` 同一算式）、按说话人取色、按行高缓存字体与字宽、相同文字相同框的标签放进 `_text_layout_cache`、窄字幕成段关闭抗锯齿；无选择时 `_paint_selection_feedback` 不再建选区矩形；`follow_playing_playhead` 在画面移动不足一个设备像素时不重建。离屏 10 种状态逐像素相同。
- **字级时间（剃刀）**：大小写/删字型批量替换存进 `term_word_overrides` 的字时间与回执一样在项目时钟上；`shift_caption` 与 `sync_caption_interval_words` 的刚性移动现在同步移动它（撤销对称），否则 `cue_words` 优先取到旧时间。
- **启动**：`ui.py` 不再在模块层导入 `studio_ui`；首页可操作 2.5 秒后 `_warm_studio_module` 在 GUI 线程空闲时（无按键、无弹出菜单）先跑 `ui.after_startup_idle` 登记的任务、再导入 Studio（不在后台线程导入，以免与 GUI 线程同时导入同一组循环引用的模块）。`quick_start` 写启动日志运行指纹（`build_identity.runtime_fingerprint_lines`，为读特性符号会导入整棵 Studio 模块树）就登记在这里，内容不变；以前它在第一个窗口之前，让延后导入在真实启动里无效。审计可用 `TWOBYTEASR_STARTUP_OPEN_STUDIO_DELAY_MS` 推迟打开 Studio（注意性能审计场景会更早建好 Studio 页）。主窗口构造放在一次 `runtime_paths.single_scan()` 里，多次模型登记扫描共用路径/记录缓存。
- **子进程窗口诊断**（`process_diagnostics`）：新子进程启动 15 秒内每 0.5 秒查一次它的窗口，之后每 5 秒；仍对每个子进程单独 `EnumWindows`（按进程过滤）。曾改成每轮共用一次全桌面快照，待机时主线程每 5 秒多出 3–5 次 ≥100 ms 停顿，已退回。
- **存储页媒体核查**：`storage_media_preservation` 完整读取全部已保存工程（含自动保存）的上限改为单文件 128 MB、总量 2 GiB、90 秒（可取消）；原 64 MB 总量让大工程库永远“不可核实”，媒体代理一律受保护。
- **界面翻译存 JSON**：英日译文由 `twobyteasr/locales/en.json`、`ja.json`（中文原文 → 译文）提供，`i18n.py` 启动时读入 `_TRANSLATIONS`，读不到时该语言回到中文并记入 `LOCALE_LOAD_ERRORS`。两份文件同键；每份的键顺序就是旧表合并后的顺序（多个中文对应同一译文时，`i18n_widgets` 反查取后者）。增改用 `scripts/i18n_locales.py`（check / missing / add），不要再新建 `i18n_round_*.py`。

## 2026-10-11（夜）剪辑助手、生成剪辑、Q/W 目标、E/R 切换

用户影响：拖入或导入录播 FLV 后，原始文件旁的同名弹幕 XML 会自动绑定（面板写明条数）；分析完成后设置区自动收起，候选列表成为主体；“生成剪辑”后整段结果自动显示在时间轴上并停在第一帧，面板写明生成了什么；Q/W 一次按键就作用在播放头处或最近的字幕上；E/R 切换不再闪旧字幕或空白编辑卡。决定见 [ADR 0104](../adr/0104-qw-auto-target-and-generated-edit-captions.md)，证据见[本轮计划](../exec-plans/active/2026-10-11-six-usage-fixes.md)。

- **弹幕 XML**：`twobyteasr/media/danmaku_binding.py` 是唯一的查找与绑定入口，只看工程主素材（原始 FLV）所在目录、同主档名（大小写、空格/下划线/连字符与 NFC 归一），唯一且能解析才自动绑定；多个、损坏、没找到、解除、文件丢失、属于另一个素材各有状态。绑定记在 `studio_state['danmaku_binding']`（含 `source_path`），只在仍是同一主素材时生效；手动选择与解除不被覆盖。解析在线程里做，结果带工程 ID 与素材路径回到 GUI 线程，过期结果丢弃。入口：主媒体导入、拖入（`_finish_media_drop`，拖入的 XML 视为手动选择）、打开工程（含识别后打开）。分析把实际用到的 XML 和条数写入 `studio_state['highlight_analysis']`，面板显示“依据：弹幕 N 条（文件名）”。
- **剪辑助手面板**：外层滚动区去掉（`_self_scrolling_context_panel`）；数据、分析、压缩口播停顿放进同一个可收起的设置滚动区，候选列表是唯一主滚动区；候选卡只保留一层边框，理由与事件全文换行，统计随“详情”展开，按钮 340 像素起排成一行；候选箱默认收成一行“1. 区间 2. 区间”，可展开调整顺序（展开后高度按行数、最多 150 像素，多出的高度给候选列表）；“返回完整录播”只在已剪辑时出现；工具面板最大宽度 520 → 760。
- **生成剪辑**：`generate_edit_command` 只取候选箱（`accepted`）并按其顺序、用建议保留区间；时间轴已是结果时返回 `None`（不压新步骤）；候选箱空、区间无效、V1 锁定（轨道锁或旧序列锁）给出原因。独立字幕工程走一次 `ClipEditCommand`：`remap_captions_to_sequence` 按源时间搬字幕，字级时间不可分，未保留的字幕存入 `studio_state['generated_edit_caption_stash']`，“返回完整录播”取回。新段记录来源片段（`segment_lineage`），V1 片段设置随之保留。完成后 `_present_whole_timeline`：暂停、缩放到整段、播放头与画面到第一帧。
- **Q/W**：`StudioCueController.resolve_edit_target` 与 `trim_to_playhead`（见 ADR 0104）；暂停时用户定位播放头的轻量高亮用同一规则（`_playhead_target_rule`），播放中、审核模式与 E 仍用 `resolve_playhead_target`。
- **E/R 闪帧**：`CaptionScene.present` 在字幕内容或叠加层几何变化且没有现成位图时立即撤下旧位图（`CAPTION_SCENE_RETIRED`），位图缓存键不含播放代次；审核上一条/下一条时预先准备相邻条目（`_warm_review_neighbors`，快照请求用 `merge=True` 追加而不顶替当前请求）。编辑卡显示前按网格规则放好位置，显示后用 `RedrawWindow(...UPDATENOW)` 让第一帧就画好；隐藏时把它让出的区域在 mpv 交换链下方的 GDI 层涂黑，避免缩放时露出旧卡。


## 2026-10-10（夜）校对后打开工作台、搜索里选字批量替换、按完整名字成组

**识别结果的两种核对**（`recognition_result.py`）：`verify_result_reference` 默认是交付核对（字幕摘要、素材/剪辑映射摘要、人工修订计数都要等于交付时）；`working_reference(ref)` 给引用加 `scope: "working"`，只核对身份（路径、工程 ID、任务、引用版本摘要、工程内识别戳逐项、素材指纹与文件大小/时间）。结果页 `_open_completion_project` 用 working 引用；交付路径（`_handle_result`、`_finish_studio_recognition`、识别后重载）不变。`ui.open_studio_project` 先调校对页 `settle_writes(path)`，保证 Studio 读到的是校对页已保存的文件；校对页 `hideEvent` 也会把待保存的写完。决定见 [ADR0102](../adr/0102-delivery-vs-reopen-reference-and-proposal-groups.md)。

**差异与分组**（`glossary_proofread.py`）：`text_changes(before, after)` 是唯一差异（逐字，拉丁字母整词），`suggestion_marks` / `change_summary` / 采用写入都用它。`TermIndex.from_snapshot` 收集所选词库的已确认规范写法与 `reference_terms`（图鉴名，类别读自 lexicon 文件的 `category`），按书写精确匹配。`issue_groups(row, terms, stutter)` 在“全部建议都未采用”的原句上用并查集分组：同一处字符的读法（选项）、落在同一个词库名字里的、两处一起采用才拼成词库名字的；每组给出 `state`（open/partial/adopted）、`pending`（有选项，或会把词库名字改成不在词库的写法）、`recommended`、`before`/`after`；结果缓存在行的 `_groups`。`_toggle_issue` 整组采用/取消（选项组逐个选），`_dismiss_group` 忽略，`_set_all` 跳过待确认组。疑似专名落在词库名字里时不再列出。

**列表**（`CaptionReviewList`）：每组一行（采用框、来源、精简差异、状态、「详情」「忽略」），展开后逐来源一行加「手动改写这一处…」；待确认组在原句里用虚线而不是红底。原句字符位置在绘制时记入 `_chars`，用于拖选（`selection()`、`select_text`）、命中测试和双击时的光标位置；落在原句上的点击在松开时才算点击，拖动只选字；右键不清选区。搜索命中由 `find_spans`（字面、不分大小写）标出，替换栏打开时每处下方显示替换结果，点击排除（`hit_toggled`）。

**搜索与替换**：替换栏（新写法、范围“当前列表/整个工程”、「替换」）与搜索框共用查找词；`replace_plan(scope)` 按完整筛选结果（不是已绘制的行）在字幕原文里计算、排除、从右往左替换，一次 `_write`；刚替换的行在本次搜索里继续列出（`_sticky`）。右键选区 → `start_batch_replace(text)`；右键建议 → 以整词/整名（`group_pair` / `issue_pair`）预填两栏。

## 2026-10-10（晚上）按需建页、界面缩放、校对页即时写回

**按需建页**：`MainWindow.studio_page` / `workshop_page` / `history_page` 是属性，第一次读取时由 `_build_lazy_page` 构造并加入页面栈（启动轨迹 `LAZY_*_PAGE_BUILT` 记耗时）。只想处理“已经有的页面”的代码用 `MainWindow.built_page(name)` 或 `lazy_pages.existing_page(owner, name)`，不能读属性。`subtitle_core._learned_term_payload_view()` 按（路径、mtime、大小）缓存词库文件的只读解析，写入方仍用 `load_learned_term_payload` 取新副本。

**界面缩放**：`ui_zoom.py`。比例在 QSettings `ui/zoom_percent`；`ZoomController` 用应用级快捷键（Ctrl+0 / Ctrl+= / Ctrl+-）和 Windows 原生 `WM_MOUSEWHEEL` 过滤（按鼠标下的控件判断，Studio、`ownsCtrlWheel` 控件和画布不缩放界面）。`apply_to(root)` 缩放样式表几何（`scale_qss`，1px 线不变）、代码尺寸（逐维记逻辑值，样式表拥有的维度跳过）、布局边距/间距、图标和代码字体；控件可实现 `apply_ui_zoom(factor)`；`uiZoomOwnSize` 跳过自管尺寸的控件；`protect_studio` 用 Studio 自己的样式表盖回未缩放的窗口样式。主题切换后 `theme_manager` 调 `reapply_all`。决定见 [ADR0100](../adr/0100-interface-zoom-and-immediate-proofread-writes.md)。

**校对页**：`GlossaryProofreadPage._write` 是唯一写入口：单条修改、采用/不采用、还原、右键批量替换（`replace_everywhere`）、Ctrl+H 都推一个 `BatchReplaceTextCommand`（Studio 打开时进它的撤销栈，否则用 `_StandalonePage` 栈并由 `_SaveThread` 保存）。撤销栈 `indexChanged` 触发 `_sync_from_project`，各行问题按新旧文字差异（`rebase_issue`）重新定位，“已采用”由文字推出。`CaptionReviewList` 自绘：原句标错字，下方按同一排版位置写替换（`line_units` / `wrap_units`），插入/删除单独标示，颜色由 `mark_colors(theme)` 按对比度取。后台检查在首帧后开始、串行运行，期间 `sys.setswitchinterval(0.0003)`。专有名词输入由 `parse_term_input` 解析（Tab、箭头、“A - B”、空格；有歧义时预览）。

## 2026-10-10 性能第二轮：大量字幕与按下/编辑后的整表工作

`CueTimingPreview.start` 只为已有准备好画面（缓存或当前画布）的字幕建视觉快照，其余被拖字幕本来拿不到画面；按下耗时不再随选区大小增长。关闭/切换工程时 `_close_project_session` 调 `CueTimingPreview.release()`（清空画面缓存并用预热代数挡住迟到的后台结果）并清空 `GLOBAL_LIVE_LAYER_CACHE`。字幕列表统计与“建议确认”筛选整轮只调用一次 `cached_review_risks`（它复制整张审核表），`_cue_review_level/_cue_review_score` 接受预先取得的 `risks`。`StudioCue.__deepcopy__` 对内建 dict/list 字段用 marshal 往返复制（值与类型不变、不共享），其他类型回落通用深拷贝；删除/合并不再在交给 `ReplaceCuesCommand`（它自己深拷贝）之前多拷一次。可重跑的真实窗口审计在 `twobyteasr/acceptance/perf_regression_audit.py`（`scripts/verify_perf_regression_headed.py`，源码或冻结 EXE），量测边界、前后数字与未处理项见[本轮计划](../exec-plans/completed/2026-10-10-performance-round2.md)。

## 2026-10-09 性能修订：资源回收与编辑延迟

关闭工程（`_close_project_session`）和切换 `project` 时，`CaptionScene`、`PlaybackCaptionCache`、`CaptionPixelCache` 在 close 后还会 `deleteLater`，close 同时放掉工程引用与物化副本；它们是页面的 QObject 子对象，只 close 会让每次打开的整份工程留在内存里。后台线程在对象已删除时发信号只安静退出。`_preview_path_project` 在关闭时清空。

`media_availability.probe_sources` 复用一个 spawn 探测进程（空闲 60 秒自退），超时、取消或回复与请求路径不符即丢弃，迟到回复不会被下一次调用读到；并发调用（重链接）仍用一次性进程。3 秒巡检结果没有变化时只刷新横幅文字，不再整张重绘时间轴。

编辑后审阅风险用 `SubtitleQCEngine.analyze_incremental_many`：上下文建一次，评估所有受影响 ±2 窗口的并集，结果与逐条折叠 `analyze_incremental` 相同。`StyleRecipe` 按内容（repr 键）记忆验证后的规范结果，marshal 给每个调用者私有副本；视觉快照由此约 4.7→1.0ms。`CueTimingPreview` 预热缓存改为 64MiB 字节预算（每帧是整幅预览光栅）。渲染修订在 `studio_state` 内容（marshal 字节）未变时复用上次冻结结果。播放节拍中的媒体路径解析（时间轴波形查找、视频合成）与代理状态检查（每源 250ms）不再每帧访问文件系统。量测方法、前后数字与未处理项见[本轮计划](../exec-plans/active/2026-10-09-performance-overhaul.md)。

## 2026-10-10 AI 词库校对改为全字幕校对工作区

**用户看到的变化**：进入「AI 词库校对」即列出当前文档的全部字幕（Studio 打开时就是编辑器内存里的那份），不选词库也能看、听、改；词库按工程记录继承；同一条字幕一行，几处问题在行内分别采用或忽略；双击（或「修改」、Enter/F2）直接改字，加入词库只是可选的「记住」；口吃整理可开关；页内修改先是“待应用”，「应用」一次写回并保存，可撤销。

**实现**：`glossary_proofread.py` 的行模型以 cue id 为键（`base` 为当前文字、`draft` 为手动修改、`issues` 为来源各异的提议：词库写法/近音、AI、默认采用的词库候选、口吃整理、疑似重复、疑似专名标记）。手动修改从“应用后会写入的文字”出发：已勾选的提议并入修改，其余提议按原文重新定位，定位不到即标“已过期”，从不复用旧下标。`inherited_library_ids` 先取 `project.glossary_ids`，没有时取识别快照 `generation_metadata.terminology_snapshot` 的库 ID，并显示识别后是否更新过（revision 对比）；新词目标只在已勾选库中选，单选自动、多选须指定。进入页面只跑本地匹配；AI 校对仍走 `preview_glossary_correction`（新增 `progress` 回调），按钮触发，可取消。后台结果按代次、工程对象/ID、每条 cue 在运行开始时的文字三重检查后才合并，并保留人工决定和手动修改。写回直接推一个 `BatchReplaceTextCommand`（`source=user_confirmed` 回执，记录每条是否手动和采用了哪些来源），Studio 打开时进其撤销栈并保存，否则走独立撤销栈+原子保存；页内「撤销上次应用」只在栈顶仍是这次写回时可用。离开页面有未写回修改时询问；切页后回来同一工程会恢复未写回的修改（文字未被外部改动时）。

**试听**：`cue_audio_preview.plan_cue_preview` 按 cue id 取当前文档里的字幕，在工程时间轴上取范围（旧源域工程经 `projected_cues` 投影；不在剪辑内时按其自身源时间），裁剪 `capture_audio_graph` 的片段，经 `timeline_media.resolve_audio_layers`（FLV 连续内容时钟）和导出/识别共用的 `compile_audio_mix` 解码；跨剪辑点的字幕按片段顺序拼接。片段静音、素材缺失或字幕已不存在时明确报错，不退回播放别处。`CuePlayer` 以请求号决定谁能播放（快速连点只播最后一次），整页只用一个 QAudioSink，结束靠解码长度与设备已播时长判断（该环境下 `stateChanged` 无法交给 Python）。每次试听写一行 `logs/proofread-preview.jsonl`：工程 ID/修订、cue、片段/素材/代理路径、时钟类型、实际解码的工程与源范围、命令和结果。

**文字质量**：`stutter_cleanup.py` 提供常用词/叠词判断与口吃整理（只改显示文字），供 `recall_gaps`、近音候选和本页共用；删除型修改经 `remap_words` 保留后一遍的字级时间，`BatchReplaceTextCommand` 记 `deletion_only`，`cue_words` 视同精确时间。证据与检查见[本轮计划](../exec-plans/active/2026-10-10-proofread-workspace-audio-stutter.md)。

**第二轮（2026-10-10 下午）**：
- 性能：匹配、口吃/统一写法/两路识别检查（`_StutterThread`）、独立模式保存（`_SaveThread`）都在后台；后台线程运行期间 `responsive_background` 把 `sys.setswitchinterval` 调到 1ms，界面线程不被 CPU 密集的后台长时间饿死（PySide 导入钩子 + GIL 是实测根因）。工作台模式「应用」只推撤销命令并交给工作台自动保存。加词条只重查受影响字幕。
- 行内提议新增 `consistency`（统一写法，`stutter_cleanup.consistency_occurrences`：按逐字拼音近音分组，优先词库规范词、用户正在改或已改离识别原文的写法，否则取最先出现；两种写法都是常用词时跳过）和 `evidence`（两路识别，`transcript_evidence.project_evidence`：以 cue 当前文字对齐 FireRed/Qwen 的 cue 证据，一致默认勾选、近似则两项并列不勾；跳过句首句尾、词库名、仅语气词差异）。两者与口吃同属 `LOCAL_KINDS`，后台匹配结果合并时保留。
- 查找/替换：Ctrl+F/Ctrl+H，「全部替换」逐行生成手动修改；工作台的 Ctrl+F 也打开本页查找。
- 列表命中框带布局序号：滚动/筛选后、重绘前的点击先按当前布局重绘再判定，避免点到旧位置的行。
- 「修改」画在字幕文字后；下拉框按主题着色。

## 2026-10-10 重叠字幕取最低空位、短间隙衔接、启动最大化

- `subtitle_stacking.compute_stack_layout`：非固定字幕取整个显示期内不与仍在屏字幕相撞的最低位置；复用下层空位时容许间距缩到一半（字形高度差零点几像素不再多占一层），向上叠时仍用完整间距。取代 ADR0098 的“后出现一律在上”，见 [ADR0099](../adr/0099-overlap-stacking-reuses-lowest-free-row.md)。已持久化的旧布局不自动重排。
- `display_timing.short_gap_bridges`：全轨空白与“同一说话人在别人字幕仍在时的短暂消失”（不越过他人开口）在 0.5 秒内时，把上一条结束接到下一条开始。识别流程 `timing.bridge_short_display_gaps` 新增同说话人一遍（仍受 5 秒上限）；工作台「时间轴选项 → 衔接 0.5 秒以内的字幕间隙」经 `BridgeShortGapsCommand`（`EditCueIntervalsCommand` 子类）一步撤销。
- 主窗口关闭时写 QSettings `mainWindow/maximized`；启动按它最大化，旧版本只存尺寸且几乎铺满可用区域（差 ≤48px）时视为最大化，还原后为默认尺寸。

## 2026-10-09 窗口恢复与字幕列表校对

Windows HWND已最大化而Qt暂报普通窗口时，`window_constraints`用IsZoomed/IsIconic共同判断特殊状态；布局、尺寸更新后重查，普通窗口只在实际尺寸/位置不同才resize/move。一次最小化恢复保留max/full，并在Qt标志领先原生HWND时完成一次SW_MAXIMIZE；消费后用户主动还原普通窗口仍可用，不循环强制最大化。

字幕列表标题行发出`glossary_proofread_requested`，MainWindow提交文字编辑、暂停播放，切到现有GlossaryProofreadPage后显式绑定Studio当前对象。返回来源记为字幕工作台；完成页保留返回结果。显式绑定不依赖保存路径，换工程后拒绝退回旧拷贝，未保存正文参与预览及原有apply_occurrences单次撤销事务。

`_TextReviewBinding`复用PreviewBinding的严格对象/版本/内容围栏，只在这类文字校对中忽略media和media_pool的duration_ms探测缓存。切页时mpv会异步刷新FLV源时长，这不是文字编辑；cue时间、源身份、锁、证据及其他持久字段仍核对，普通查找替换围栏不变。默认打开只匹配本地所选词库，AI请求仍由按钮触发。正常源码、冻结程序与原入口检查见[本轮计划](../exec-plans/completed/2026-10-09-window-proofread-daily.md)。

## 2026-10-09 重叠紧凑排列与交接收口

后出现的字幕放在仍重叠的较早字幕上方，使用当前字面和实心描边边缘加小间距（1080画布16px）分配，不再用整个重叠组的最大高度建等高槽。位置在生成或显式重排时保存；较早字幕消失后，上层字幕仍保持原位至结束。淡阴影模糊外圈不重复计为空白，背景、实际阴影偏移和动效包络仍占空间；HTML继续走既有测量/回退提示。

`stack_batch_presentation` 仅在批量预设/样式同时应用位置且开启自动避让时，将布局结果加入同一个 `SetCuesPresentationCommand`。单句拖动、保留位置的批次、位置锁与关键帧保持原约定。普通打开和播放不重排，已存手工位置不静默改写。连续交接 A→A+B→B+C 时 C 回到 A 空出的底部位置（2026-10-10 起，[ADR0099](../adr/0099-overlap-stacking-reuses-lowest-free-row.md) 取代[0098](../adr/0098-compact-overlap-and-word-handoffs.md)的“C 在 B 上方”），画面不够时给出空间不足提示并选屏内可用位置。

`subtitle_layout_ui` 预览围栏忽略自动保存的播放头/缩放/滚动/选中项/面板尺寸，仍核对工程内容和对象身份。`display_handoff_ui` 绑定文字、时间、说话人与证据引用，并在应用前重新核对建议结束时间；旧预览不能覆盖中途编辑。说话人收口使用 `display_timing` 字词政策4，不改原始来源。源码窗口及副本导出已验证；随后合并进10月9日窗口/校对日常构建，原轮范围见[计划](../exec-plans/completed/2026-10-09-compact-overlap-handoffs.md)。

## 2026-10-09 当前截图与字幕编辑响应

“当前截图”现在与播放器使用同一份连续素材及剪后时间映射，避免有时间戳空洞的 FLV 截到别的时刻。文字、位置和样式编辑不再反复复制整份识别资料，波形缓存释放也不占用界面线程；批量样式修改复用稳定的样式身份，避免越改数据越多。实际窗口、打包程序与测试范围见[本轮计划](../exec-plans/completed/2026-10-09-cover-edit-performance.md)。

`frame_export.save_project_frame` 在后台先调用 `timeline_media.resolve_frame_graph`，只保留截图时刻启用的视频片段和对应素材，再通过已有 `resolve_video_graph` 绑定内容时间域；不准备无关的后续视频或音频。输入图保持冻结，canonical 路径和持久片段坐标不变，回执记录 `media_timebases`。

`StudioRevisionStore.consume` 只标记保存版本待更新；`persistence` 读取或既有保存边界的 `refresh_persistence` 才冻结完整快照。渲染版本仅携带绘制实际需要的翻译元数据，完整识别证据和其他生成元数据仍进入保存版本。`WaveformCache` 析构先转交旧租约，再由单一后台线程释放，排队期间继续保护缓存。样式 ID 从稳定预设派生，沿用原应用范围、交易和撤销规则；不改工程格式。

2026-10-08 来源候选边界：单模型的多段观察合并时，只要有一段是未精确对齐的context，整个拼接候选就不能作为局部全文直接采用；卡片显式显示“原始段上下文 · 仅供参考”。相同当前文本可合并来源标签，但原始三路记录仍独立保存。不能用“其余段局部可用”将邻句文字变成当前句的一键替换候选。

2026-10-08 编辑交互：组拖动统一解一个 delta，8 个逻辑像素吸附阈值、排除移动边界并保持内部几何；Ctrl+A 按时间轴/列表/文字焦点分域。Ctrl 仅在同说话人相邻接缝进入双边修剪（可闭合这对字幕不超过250ms的小间隙，最短50ms）；正文仍为多选。呈现边界不裁掉或拉伸字证据，整体移动只平移，结构事务恢复自己的字回执后不再二次同步。视频真实空隙可点击/Delete/右键波纹删除；其他轨有媒体、受影响锁轨或关闭字幕波纹同步时原子拒绝。Windows Bounds 在一次最小化恢复过渡中恢复此前 max/full 状态，普通窗口保持原 geometry；无循环最大化计时器。原始来源与呈现区间的契约见 ADR0096。

2026-10-08 空隙切换约束：进入无媒体区先切换为工程钟并递增 clock generation，再解绑旧媒体；延迟UI位置样本同时核对 generation 与 mode。所有预览目标（视频、音频、退化主轨）携带原始 asset_id，连续代理路径只用于播放，不用于反查素材时长。退出空隙恢复原资产时长后再发深源 seek。源码真实验证与未完成条件见 `2026-10-08-studio-seven-issue-repair` 计划。

## 2026-10-08 剪后 FLV 时钟绑定

识别、音频与直接/合成视频导出通过 `timeline_media` 将工作图绑定到预览同一逐源 continuous proxy（ADR0095）；不改 canonical 原路径和持久片段坐标。工程首次加载直接选择保存播放头处的片段/代理，避免先打开深处原FLV再等待换绑；换源恢复主素材时以 asset_id 查找时长与元数据，避免代理路径匹配失败后把深源 seek 钳制为短工程总长。原159cue源码59门、新API源码59门、冻结MOSS57门及日常根入口API59门通过；相关声学/高亮待签限制见active plan及本机交付。

## 2026-10-08 工程库删除、窗口恢复与编辑手势

卡片和批量删除共用 `_remove_recent_project_metadata_batch`，以绝对路径和Windows大小写归一清理recent、索引与内存列表；删除后递增扫描代次。索引落盘与删除由锁串行，旧代次不得写回，过期扫描回调重扫。已连接磁盘上尚未创建的库目录显示空态，盘不可达/其他读取异常继续显示诊断。

DesktopIntake与完成通知恢复最小化窗口只清除WindowMinimized位，保留最大化/全屏；尺寸柄随窗口状态更新。选择工具Alt从块中部或边缘拖动通过group_copy_committed→copy_selection_command完成：深拷贝选中字幕/AV，新UUID，关联视频与音频重绑，声学来源receipt保留；原内容保持。使用既有交易校验与一次undo，锁轨、负时间、媒体碰撞沿用命令约束。Ctrl字幕中部拖动转换为终点调整，选中字幕起点不变，同增量改变终点，最短50ms；预览不写工程，Ctrl单击仍切换多选。时间轴“添加字幕”与T共用controller，在播放头创建并进入文字编辑，锁轨禁止创建，短素材剩余时长夹取。没有增加工程schema字段。

## 2026-10-07 全应用语义视觉体系（ADR0094）

样式分层不变（旧 QSS → `qss_retheme` 映射 → token 生成层），但最后一层的所有权明确：`design/control_qss.py`（控件状态）、`design/surface_qss.py` + `design/semantic_qss.py`（表面与语义：导航选中、状态胶囊、分类胶囊）、`design/studio_qss.py`（Studio 组件）。页面局部 QSS 只管布局。`ThemeDefinition` 冻结字段不变，新增只读语义属性 `accent_text/accent_tint/info/success_soft/info_soft/hairline/log_background/log_text/role_colors/on_vivid`；旧暖色“活动边框”字面量映射到 `border_strong`，焦点环只由控件层用 `focus`。字重：Medium 正文/控件、600 唯一强调、Heavy 只做展示标题。

2026-10-14 主题系统（[ADR0119](../adr/0119-themes-are-tokens-plus-traits-not-key-branches.md)）：主题共 15 套，`ui_theme.THEMES` 是颜色表（字段仍冻结），`THEME_TRAITS` 是每套的特征（分组、四语说明、按钮文字色、强调文字色、身份色、首页分区色、Studio 入口卡色、日志色、选中底色比例），缺项由颜色表推导；深浅色只看 `theme.is_light`（窗口背景亮度），代码里不再出现按主题名的分支（测试扫描）。`timeline_theme` 对原 5 套用手调板，其它由 `derive_timeline_palette` 生成并配 `TIMELINE_TUNING`。`qss_retheme` 在换色后把“强调色/状态色底上的白字”改为 `text_on_accent` / `on_vivid`。模型工坊评分条的底槽与填充改由主题颜色推导。外观页的 `theme_gallery.ThemeGallery` 按分组显示主题卡（`paint_theme_miniature` 画小型界面），点卡由设置对话框即时 `apply_theme` 预览，`done()` 未保存时恢复打开时的主题；对外仍提供 `currentData()` 等下拉框接口（`theme_combo` 别名）。

识别进度页由 `progress_widgets.py` 提供阶段卡（等待/进行中/完成/完成·有回退/失败，回退来自 `polishing_summary.fallback_*`、`grouping_api_fallback`、`text_ai_terminal_failure` 真实事件）、一阶段一行的任务动态、主题化日志（复制全部、放大，分栏与放大状态记入 QSettings `progress/*`）。完成页两折叠区默认折叠并在标题行显示首条事实，三主操作与三次操作共享三列网格，重试只在适用时出现于摘要提示行。首页识别方案三卡使用身份色 `role_colors`（类别非状态），素材卡已载入为 success 就绪态。2026-10-08 首页：顶部素材（空态大投放区，载入后收回一行）；左约 1/3 为字幕工作台入口（`home_studio_entry.RecentProjectHero` 最近工程封面 + 渐变遮罩 + 名称信息，`RecentProjectList` 另 3 条最近工程，点击直接打开该工程；只读 recent 记录，不改工程/配置格式），高度跟随右列；右约 2/3 为一列：识别方案（卡片行按窗口档 300 或 240–296）、AI 智能断句卡（分组只读开关状态）、内容与术语（下拉 + 最近内容胶囊｜术语库校对面板，联网核验在卡片标题行）。外观在 `design/home_qss.py`。 M10：三块各有低饱和分区色（`ThemeDefinition.zone_colors`：工作台莓粉紫红、AI 洋红瑰紫、内容灰紫偏青）；AI 智能断句表单在其卡片内原位展开/收起（工坊借用后回到卡内）；内容与术语为两块等高内框（内容选择｜术语库校对与联网核验并列）；底部列出具体缺项按钮与开始原因链接，开始按钮启用条件不变。 M11：识别方案工具列在“本批字幕”标题行；工作台封面随窗口（≤16:10）+ 两个其他工程；AI 智能断句改为独立对话框（固定标题/关闭与取消/保存，中间滚动，Base URL/协议/输出能力在各 endpoint 的进阶组，取消按快照恢复），首页卡只显示服务·模型与“已保存/密钥/连接测试”三项事实；底部只留一组可点击缺项。Studio 只调整工具栏/命令栏/筛选/审核入口外观和 `timeline_theme` 调色板，不改面板职责、工具顺序、布局记忆和用户字幕作品。 2026-10-08 起（M12）进度条恒为确定进度：`progress_model.py` 按本次真实步骤数（11/10/8）映射四张阶段卡并计算“已结束步骤 + 运行中步骤真实批次计数”，保存步骤完成前封顶 99%；当前步骤卡显示动作标题与已运行/已输出 tokens/最近输出/运行方式等真实数据，处理记录用易读步骤名并在任务结束时收尾所有运行中行，“最新识别内容”只取带文字的真实事件（FireRed 证据、临时转写、AI 校对结果、最终字幕）；左列在短窗口内部滚动，避免 height-for-width 把窗口撑高。 2026-10-08 起（M13）进度页去掉总览外框：无框页眉（标题、素材名、已完成步数、已用时、百分比）+ 进度条 + 独立阶段行，与下方两列共用页面边界；当前步骤以动作标题为重点、数据一行、运行方式降为小字；处理记录为左栏主体；所有时间（任务、步骤、记录、最近输出）同一 perf_counter 基准且最近输出不超过步骤时长。导出完成页（`export_success.py`）为整页结果工作区：页眉返回剪辑/再次导出，左大海报、右成片信息与“播放成片 > 在文件夹中显示”两级操作。 2026-10-09 起（M14）结果页“AI 词库校对…”进入 `glossary_proofread.py` 工作区：左整理词库（勾选、手动加词、浏览规范词），右为既有 `preview_glossary_correction` 生成的逐处建议（原文/建议高亮、命中词条、上下文、可播放该句原音），勾选确认后经 `apply_occurrences` 一次写回（工作台打开时走其会话），结果页预览、导出与工作台读取同一工程；完成页字幕预览可滚动查看全部字幕。 2026-10-09 起（M15）完成页条数取自保存的工程（与预览同源，与识别产出不同时注明“识别时 N 条”），“部分AI校对未完成”可点击进入 AI 词库校对；校对行说话人用显示名，来源标签与人工复核状态分开；词条冲突逐项由用户选择写法（仅本工程，生成优先级调整后的快照副本，不改词库），选择记入校对回执。 2026-10-09 起（M16）时间轴轨道自标尺下方排列、富余高度先加高波形再加高字幕轨、余量留在轨道下方；入出点行移出工具栏（右键菜单显示与清除范围，I/O 同位再按取消）；字幕列表默认双行阅读视图（可切回表格）；样式面板“应用到”置顶、预览当前选中字幕、预设一行、外观每项一行。

## 2026-10-07 R3 最终冻结与保留作品验证

源码验证副本隔离后，正常冻结Studio181门/exit0通过并看过实际三档缩放、中文编辑及取消截图。2.117s请求实际写入/成片128帧@60fps，末PTS127/60；视频量化时长128/60=2.133333s，首尾帧真实解码，旧R2 127帧失败原件保留。原工程/原字幕时轴不重写。GUI案例无音轨；按原请求trim音频的证据归CPU四例，不能合并成GUI音频通过。

认可木刻v5原字/字体/双框/材质/420ms入场与315ms退场，经独立Node/CDP/私有Chrome/项目FFmpeg9求帧、60fps透明输出再由冻结Studio三档缩放合成；不调用Remotion compositor/Rust/n7媒体二进制。完整生产AI、HTML高保真、VisualGraph、模板和安装回退仍保留，最小验证不代表完整迁移。替代组件原生构建/许可门与大迁移确认继续开放。人工编辑保存重开、分轨输出、真实编码取消及源文件保护有本轮回执，历史PENDING/FAIL不回写。

2026-10-07 R3预冻结：合成raster按原请求半开时域求N个真实视频采样；FFV1以-frames:v N编码，resolved内部job按N/fps传递输出边界。原生、高级最终合成和静态Graph专用分支均消费同一严格帧钟并限制N帧，非合成分支保持原行为。最多一帧的视频量化边界不重写用户时间轴/字幕/原请求；音频mix、原声和concat均按原请求区间trim，不延伸或stretch。composition-frame-clock.json记录请求范围/首尾有理数PTS/帧范围/真实写入及退出码，容器仍需实际ffprobe和尾帧解码。CPU四案例已验证128非整帧/126整帧/不足一帧/59.94fps尾采样，正常新冻结GUI未执行。

## 2026-10-07 统一候选与保留作品验证

导出媒体预检与实际 raster 共用输出 fps/start/duration 帧钟，仅检查半开区间内真正会被输出的帧，并合并现有转场 handle。短导出不再因为未使用的整片 exclusive-out 失败。原 MediaIndex 一源帧边界规则保留，hold 明确记录；越界仍拒绝，不改历史工程时长或字幕。退休音频接收连接关闭时的 Windows PeekNamedPipe TypeError 仅在关闭/连接已替换/generation 退休可证时结束，活动错误仍暴露。

认可的木刻 v5 作品以原 HTML/CSS、字体、纹理、配色、文字及完整压印/收齐退场进入直接 CDP 求帧与独立 FFmpeg9 ProRes4444 原型。126 帧/60fps/2.1s 原动作保留；127 帧尾保护只增加原2100ms全透明边界帧。透明误差、重复微小像素差、seek、字体、取消及真实依赖分别记录，不能推广为全部模板迁移或许可放行。

生产 `renderer/service.mjs` 与 `export-browser.mjs` 仍依赖 Remotion4.0.513；Player、TrustedSubtitle、VisualDesignGraph、Root/Composition 及多 cue 全局组合没有被单 cue HTML 原型迁移。本轮不删除 AI 特效字幕，不改变日常实现；下一步替换 transport、任务/取消/资源/字体屏障并做完整多 cue 回归，需要用户后续确认。GSAP、Chromium、Node、FFmpeg 及字体各自许可/构建材料条件继续开放，详见 `licenses/REMOTION_DEPENDENCY_AUDIT.md`。

完成页 audit 按既有 CompletionInfoPanel 实际1px边框合同校验外panel齐宽、内header精确内缩，而非拿内header与外content同宽。生产UI未改变，旧失败原值保留。真实正常入口/冻结验证及当前限制由统一候选计划和交付回执维护。

## 2026-10-06 可选识别证据

VibeVoice主稿和DiariZen身份沿现有Recognition结果进入Studio，不改工程版本或人工编辑契约。模型原生未知概率在附加evidence为null，保留`timing_precision`、`speaker_evidence`、原生块序号及timestamp来源；本地仲裁不得丢弃这些键。可靠字级对齐与块级待审分别标注。DiariZen不复制重叠文字，也不强制重命名已有人工speaker；名字/颜色/位置与重叠仍由Studio编辑及保存/export流程拥有。实际冻结150cue工程经正常窗口保存重开、名字/颜色与三组手动style位置、8份combined/per-speaker SRT/JSON导出保持；位置经真实模型设置后进入GUI保存，未冒称鼠标拖拽已验。剪辑使用生产snapshot/render/attach链和实际冻结识别队列验证，无原工程写回。像素截图、源码/冻结工程证据及听审未执行范围见本轮交付。

## 2026-10-06 真实历史维护、当前正文术语与工具栏

`StorageService` 扫描只读；手动安全门与自动年龄／预算策略分离。strict legacy 按 producer 格式与来源证明、PID/create_time、fresh lease／fs 以及已保存和当前未保存的强媒体引用逐对象判定，打开任一 Studio 不再全局阻止旧缓存。未知、仍被使用和可能唯一媒体保留并显示原因，0 B 普通集合禁确认；完成后重扫、重绘实际回执。独立资产逐 SHA 保存后仍保护旧唯一缓存，只有正常重新关联并保存工程、全部强引用迁移、fresh proof 保持才允许另行手动确认，自动继续保护。另存资格与清理资格分别判断。

术语本地预览读取当前正文及当前已保存词库快照，original/local/AI/final diff 分开；当前窗口可确认缺失关联并保存后立即刷新，合理低置信建议默认未选，无效输出及召回缺口可见。候选 occurrence 使用明确 processing ID 绑定当前 cue，逐 match 核坐标／当前 heard／完整 Latin token，禁止将聚合的其他 cue span 用于当前正文。规范昵称仅复用原名字整段派生显示，不伪造英语声学字戳、不覆盖原 ASR。真实 r53／48 条工程的五处名称初次源码正常应用保存，最终包在已规范正文上本地 0 修改／0 API；旧 e6 的一次真实 AI 属历史运输证明，另五条关联仍待确认。

时间轴命令栏固定五完整功能组：编辑；播放／时间码／倍速／音量；诊断／缩放／适应；波形／缩略图／跟随／吸附；AI。只对 `#studioTimelineCommandBar` 使用局部样式，组内居中、保留 stretch；范围及帧／封面动作仍在下一行。窄窗整组有序换行，真实 QWidget 的 heightForWidth／minimumSizeHint／updateGeometry 将所需高度交给父布局，不使用全局字号、物理坐标或反复延迟刷新。相同逻辑尺寸及 DPR 的旧新整窗、最终五入口／窄窗／恢复／交互已有证据；三主题整窗 Qt 单色抓图未签收，bar／range 原图独立核验。

[本轮交付与分项证据](../../releases/local-real-storage-glossary-toolbar-20261006/README.zh-CN.md)、[完成计划](../exec-plans/completed/2026-10-06-real-storage-glossary-toolbar-repair.md)。下方同日章节为此前阶段，按上述当前行为解释。

## 2026-10-06 存储、媒体消费者与词库输入

设置中 `StoragePanel` 复用主题／设置保存入口，扫描及清理均后台可取消。`StorageService` 按真实运行路径登记producer、来源、重建与PID/create_time租约；扫描不刷新last_used。waveform／filmstrip／共享PCM／高保真PNG只登记实际生成缓存，原ASR、字戳、远程结果与采用的设计源保持。默认预算10GiB/7天，日志14天/200MiB；自动维护延迟60秒、15分钟检查空闲、最多6小时执行一次，仅查登记及明确下载receipt，不遍历全盘。

FLV 默认原路径播放／音频解码，只有明确兼容用途才请求整片代理；缓存用源身份和参数复用、跨进程锁与临时文件失败回收。源失联副本保护，用户显式另存经SHA校验的独立资产，再走既有媒体池重新定位／撤销／保存，不静默改工程。mpv有限位图槽位按ACK保活，关闭等待自有线程再回收；源设计文件不在该协议内。

完成页父面板包住标题／正文，统一18逻辑px内边距；主卡30px标题、36px图标、16px说明共享基线居中，保留默认摘要／三列／键盘。原词库正常双字段是别名→规范词，单独快捷映射模式支持箭头、Tab、空格与带空格短横线、引号，逐行冲突必须修订确认；普通多词／连字符名称不拆。仍使用原库ID、大小写、revision、快照和草稿保存／放弃／取消；主窗口退出也检查草稿。

边界约定见[ADR0091](../adr/0091-owned-storage-lifecycle.md)。验收含正常入口整窗及小媒体／保存／持久化，物理IME与全部声学准确率不在该证据范围。

本轮最终独立入口、实际正常GUI和源码／冻结验证范围见[交付说明](../../releases/local-storage-model-completion-input-20261006/README.zh-CN.md)及[完成计划](../exec-plans/completed/2026-10-06-storage-model-completion-input.md)。分发17360文件运行后逐SHA保持；此前日常和r4作为独立身份保留。

## 2026-10-06 完成页真实摘要与最终 r4 整窗

完成页默认显示任务与日志摘要；本轮保留任务实际为4行任务、6行日志。摘要读取当次结果、阶段、词库和审核回执，先列召回缺口与被拒建议，再列完成阶段。本地名称规范化、AI提出/采纳/拒绝、执行成功与仍待审的质量状态分别显示；任务没有记录场景时显示未记录，不拿当前设置补写旧任务。三个主动作和三个次动作继续共用等宽三列。

两个面板独立支持摘要、全部详情、手动收起。窗口变化只调整真实内容周围的有界留白，不改变用户主动收起状态，也不以空摘要行或无限行距填满窗口。详情使用有界滚动区；窄窗改为单列纵向滚动。主动收起后的较大下方留白属于用户选择，不套用默认摘要的底边门。

最终完整 r4 独立入口为 `releases/local-completion-glossary-context-20261006/2ByteASR-r4/2ByteASR.exe`。自然实际DPR1.75与受控Qt DPR1.5两组各73检查、9张原始整窗通过，provider0、进程退出0；18张均逐张实际查看。普通窗口2047×1116逻辑px及默认最大化的底边均28逻辑px；自然最大化2194×1194的行距37–38，受控1.5最大化2560×1393的行距57，后者视觉更松但仍有界，不宣称两组同等密度。全部PNG的SHA、实际DPR、窗口/面板/行/按钮/滚动测量与视觉结论见[最终视觉复核](../../tmp/completion-glossary-context-20261006/frozen-completion-r4-visual-review.json)。

本证据回放真实旧299秒任务的50条字幕、r51词库和未记录场景，不代替新ASR、r57词库或新云端质量验收。极端4K逻辑高度超出真实4/6行信息容量时允许有界底部空白，不承诺无限填满。640×440窄窗初帧需下滚才能到动作，顶栏品牌缺末尾R；全部详情首帧亦需滚动。EN/JA标题与动作文字可读且完整，部分诊断、摘要模式、描述仍为中文，语言选择框仍显示中文；布局通过不等于完整本地化。受控Qt倍率不是物理系统DPI切换，静态截图不替代按钮执行或跨会话持久性。见[本轮计划](../exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)。

## 2026-10-06 旧工程显式预览与可复用初始位置

普通打开不静默改交接时间或初始排版。时间轴「调整」菜单（2026-10-18 起）一键提供“重新排版选中 / 全部字幕的位置”（`subtitle_layout_ui.rearrange_now`，与预览同一个撤销命令，默认保护手动坐标和关键帧）和衔接短间隙；交接结束时间预览与当前/已选/说话人/全部重新排版预览收在其「更多」子菜单，应用各自一次undo；工程变化使旧预览失效。重排默认保护手动坐标和关键帧，只有明确勾选才重置所选基础位置，关键帧仍保留。预览本身不写权威模型。

新布局按整个半开区间集合一次计算，使用可复用的等高band（当前cluster最大可见墨迹+装饰/运动+间距）。不同字形几像素差异不导致交接链逐层上爬；100条最多2并发的链只需2槽。人工位置/范围外cue是固定障碍，缺HTML测量或高度不足有明确提示。播放、暂停、seek、选择、resize读取已保存锚点，字幕端点与来源证据仍按识别层政策区分真实/未验证重叠。

`recognition-correctness`源码r11/冻结r1正常入口各117门、20张native窗口图与2张真实压制抽帧，旧48cue回放、预览/undo/redo、两次同名独立交付、手动/关键帧保护及正常词库保存通过。另以实际cold3保存的原ref从正常完成页打开57cue，媒体67.653s/AV双轨入点0、图/字幕摘要/锚点在播放seek/resize与保存后保持。异步waveform仅补未知时长；块取整不得扩写已保存媒体时钟。SRT/ASS/TXT/JSON各57valid，正常按钮实际压制15–28s MP4并查看规范字面。窗口阶段不重新推理、不等于真人声学听审；云端降级限制见[本轮交付](../../releases/local-recognition-correctness-20261006/README.zh-CN.md)。

## 2026-10-05 完成页宽幅与视频平均目标

本段覆盖下文旧完成页1120/小字体/12px网格与r7待构建目标。完成页用实际scroll viewport的6%双侧边距形成约88%内容宽度，3400逻辑px上限只保护超宽屏；导航父容器在完成页单独去掉12px top，摘要距导航28px。字体为摘要30/主卡22/正文15/辅助16px，折叠50、主卡196且服从字体内容最小高度、辅助52；共享三列间距18、排间16。长译文按三卡共同的最大文字高度自然增高，短窗用本地sizeHint防按钮压缩、超高内容滚动；不改全局DPI或缩放整页。正常GUI源验证及同构建候选DPR矩阵由本轮plan记录，离屏43项不是最终窗口签收。

`StudioExportWorkspace._render_settings` 以可见rate_control规范化一次RenderSettings并提交未失焦spinbox草稿；手动参数使预设/质量显示custom。`_job`接收该同一对象并捕获工程修订，队列去掉Qt瞬态再deepcopy冻结全部设置/AV图/工程。目标视频平均值与独立max_bitrate值分别构造，目标分支排除CRF/CQ。

`export_run_log` 在Python实际Popen和export-only Node子进程边界记录job-owned argv/完整stderr/退出/回退，透明段线程各自copy_context；原始媒体stdout不日志化。实际引用的 `-/filter_complex`/`-filter_complex_script` 文件按actual cwd保存脱敏文本及原/保存SHA，临时目录删除后仍可审查真实graph，缺失记read_error不重拼。cache hit仍可能有理想命令trace，实际launch只按processes/children日志判断。`export_bitrate` 在worker用呈现范围与video/audio packet字节独立测量，容器速率沿原completion_statistics单列。成功页显示请求/实测/实际模式，超过目标±10%保留文件并显式提示。正常159.4秒实际工程已单遍10327.761kbps，不触发两遍。普通ASS和staticAdvanced的direct AV graph请求copy均实际AAC192k；7处相关before/current精确分支不变，真正流复制未签收，不能引用早期错误摘要作为copy证据。Remotion ProRes4444字幕层不宣称完全无损，原源片直接进入最终合成。边界及实际用户CRF/队列/候选证据见[ADR0088](../adr/0088-effective-export-target-and-process-evidence.md)。

## 2026-10-05 初始重叠布局与人工位置

`subtitle_stacking.initialize_project_layout` 是生成或显式编辑操作：新字幕在既有样式、序列和工程继承完成后，按完整 cue 生存期的真实时间重叠分配初始位置。先出现的字幕优先留在底部，后出现的字幕取整句期间不相撞的最低位置（底部空出来就回到底部，ADR0099）；说话人 ID 与轨道顺序不决定上下位置。不重叠的字幕复用底部位置，已有初始布局或人工坐标成为固定障碍，新加入字幕不会移动这些对象。测量采用实际字体可见字形、换行、缩放、描边与支持的装饰/运动范围；1080 高度下可见间距目标为16px，按视频坐标同比缩放。空间不足或 HTML 装饰缺少实测边界时保留明确警告，不静默缩小字号。

位置在既有 `cue.transform.initial_layout` 扩展区保存，包含版本、视频坐标锚点与初始分配来源，不提升工程格式版本。`style_resolution` 的优先级为默认/派生样式位置 → 已保存初始锚点 → 人工 `position_x`/`position_y` 或网页整体 `web_placement`。`visual_snapshot`、播放缓存、ASS 与视频输出消费同一已解析坐标，运行期不再计算或叠加自动 offset。播放、seek、选择、非位置样式修改、窗口/DPI 变化和保存重开不会重新分配位置；旧工程载入与渲染也不补造初始布局。拖动的临时 render revision 同时覆盖 source 与独立 timeline cue 的 transform，最终提交前不覆盖权威工程状态。

位置 inspector 明确使用当前字幕、当前说话人或全部字幕的既有作用域，人工编辑只写目标 cue 的坐标覆盖。字体等非位置修改保留各自锚点，不因批量几何开关压平成一行。时间轴的“新字幕自动避让”开关仅控制新字幕生成策略；「调整」菜单的“重新排版”（一键：选中或全部；「更多」里可先预览当前、已选、当前说话人或全部字幕）明确重置该范围位置，通过一条 presentation command 撤销/重做，未选字幕保留人工坐标。HTML 装饰边界仍通过同菜单的显式测量入口取得。详见[ADR0087](../adr/0087-persisted-initial-subtitle-layout.md)。

部分作用域编辑先复制仍被范围外 cue 引用的样式及 rich recipe，包括共享 Remotion 用户样式；原工程基底和范围外 recipe 保持。多 cue 编辑继续从当前目标 cue 取得既有图层/运动，不因本机预设库缺少该用户样式重新构造。真实 GE 的共享样式曾使当前字幕改 Y 同时改变其余23条；该分支已由提取的真实 style/recipe 记录回归覆盖。

本轮七文件最新离屏回归50项通过，含实际 LIVE 字形 alpha 边界、人工交换顺序、作用域及保存重开/ASS/revision 一致性；另有既有 style-controller8项通过、2项准确baseline失败排除，单列不混为全库绿。正常入口 `persisted-layout` 审计准备了真实43cue GE副本与明确标注合成时间的初始布局夹具。真实窗口、拖动、mpv合成图和生产视频/候选EXE由独立串行验收，离屏通过不代替这些门。

源码 `layout-source-r5/layout-result.json` 正常入口279门通过，实际DPR1.75、6次生产播放按钮暂停、13次指定时刻核对、两份生产x264视频全片解码、GUI正常退出。每次重开先等待mpv/Clock暂停且稳定200ms，再seek核对工程时间、生产seek trace时钟目标及decoder媒体位置；40ms帧容差保持，逐cue真实非空alpha和期待集合一致。真实GE工程5.232s对应原视频约16.158s，禁止混用两域；之前候选r3缺此暂停步骤的失败留存，不推定冻结产品渲染缺陷。build-r4 的原六组GUI通过保留为末词来源覆盖修订前证据，最终资格已撤销；r5/r6继续保留中间构建/GUI证据，新增QC置信度门后的最终build-r7七组真实GUI及Build Truth待验。

## 2026-10-05 姓名提交与完成页共同网格

`SpeakerManagerDialog` 将稳定 speaker ID、当前姓名编辑身份和批量勾选集合分开。姓名输入只在 Enter、失焦、切行或关闭边界通过一条 `SetSpeakerCommand` 提交；输入字符不重建表格，也不为每字增加 undo。同名不合并身份，非法空名保留编辑草稿并就地提示。IME preedit 期间不提交，最终 commit 后可立即失焦保存。刷新保存当前行、勾选与滚动，姓名框 Ctrl+A 只选择文字；`应用颜色与样式` 继续使用勾选作用域，真正的删除/合并确认保留。提交与 undo 同步更新表格和既有 Studio 姓名显示查询。

完成页保留葡萄紫主题与导出字幕、打开字幕工作台、返回主菜单三个主动作。`CompletionContent` 去掉前置比例弹簧，摘要从导航下22个逻辑像素开始；两条 accordion 各占整行。`CompletionActionGrid` 把三个主卡片和三个次按钮放在同一等宽网格，水平/垂直间距12，次按钮50高；窄于960逻辑像素后单列滚动。失败重试占额外整行，不改变前三列关系。`CompletionMoreButton` 自绘箭头垂直居中。三语翻译正常为 QPushButton 设置文字派生 minimumWidth，该值不是永久固定列宽；验收以共同边缘和实际 resize/恢复几何为准。

本轮姓名5、完成网格2、既有完成动作16/姓名7/说话人管理1项离屏回归共31项通过；中文输入覆盖是 `QInputMethodEvent` 协议事件，未代称物理Windows输入法。源码正常入口 `tmp/five-fixes-20261005/five-ui-source-r2/result.json` 实际DPR1.0、61个检查和10张完整窗口截图通过 Home→真实GE43副本导入、审核面板、溢出菜单、姓名Enter/中文commit失焦/切行/关闭、undo/redo/save/reopen及宽窄完成布局，provider0、GUI正常退出和原件SHA保持。独立完成页 `completion-source-r2/result.json` 的1292个检查/36张截图覆盖保留JDG报告、三语/折叠/resize/最大化/窄窗；before在`completion-before-r2/`。这些是源码正常GUI证据，最终候选EXE与100%/125%/150%缩放由root另行签收，不把这两个结果合称冻结通过。

## 2026-10-05 多源文字覆盖与当前审核状态

逐cue的来源卡片读取保留的独立原始 ASR 文字及范围，`Current` 只表示当前待审核文本，不计模型票。同文的一张候选卡可以有三路支持者；原始模型之间分歧、当前或模型文字差异、已知文字投影缺口分别保留。`text_spans` 标明规范化字符范围，不能用时间窗完整代称全文完整，也不能据此生成声学字戳。timeline投影使用真实 native word-clock 锚点及receipt冻结 `source_start_ms` / `source_end_ms`，不按字符比例铺满当前cue、不填原空档或扩窗；exact native词钟不足时保留unknown，合法移动/ripple继续保存真实证据。当前运行期审核缓存只由新的分块QC扫描建立，停止历史统计 fallback；旧工程的原统计字典、人工审核状态、文字与原 evidence 在只读查看/保存重开中保持。

置信度截图复审另暴露QC旁路：三路hypothesis实际confidence=None，段级0.78、FireRed alignment0.889与Qwen旧占位0并非同一语义；`_confidence_values` 又把含confidence键的availability=false解析为0，产生“主识别置信度约0%”假提示。来源范围面板已过事实保持，此新门尚未闭环。窄修需只消费真实可用数值、保留实测0并排除占位/布尔，将未知明确展示为未知；source NEW48-r3、service-r10/gui输入6及最终r7七组冻结验收待记录。

最新当前GE43只读回放 [evidence-replay-r4/replay.json](../../tmp/five-fixes-20261005/evidence-replay-r4/replay.json) 为 `(minimum, maximum)`：5条 `(3,3)`、37条 `(0,3)`、1条 `(0,2)`；missing0、partial38、范围unknown11、原始模型分歧26、当前或模型文字差异29、已知当前文字缺口2，分类可重叠。旧r2的35条名义full因字符比例补满空档，保留历史，不作最终统计。生产识别产物经 `create_studio_outputs` 新建另一身份的48条工程并执行/保存正常timeline：[recognition-to-new-project-r4/result.json](../../tmp/five-fixes-20261005/recognition-to-new-project-r4/result.json) 18检查通过。hydrate前源域各48路观察、full4/partial44/unknown0；正常timeline局部观察MOSS48 / FireRed47 / Qwen48、partial44/unknown7/可信full重叠0/已知minimum0为41/missing0，原始投影分歧29/当前或模型差异31/已知文字缺口2。7条unknown缺exact native词钟证明，cue23 FireRed文字无法投影当前选中词范围；原50证据的48条三路原文字典保持，不能称模型未执行。

正常GUI曾暴露 `ensure_independent_captions` 扩大冻结范围、将cue48末词误标full/noReview；对应r3源域15项、旧109项及r5中间构建保留为历史。窄修后正常timeline末句投影前10字，Current12字、minimum0/temporal3/model-conflict=false/review=true，末词“情况”仍待检查；cue3一张同文卡有3支持者，但scope2570–3590ms相对当前2567–3683ms为partial。111项定向+37项交叉已全部重跑通过，详见recognition架构；[recognition-new48-source-r2/result.json](../../tmp/five-fixes-20261005/recognition-new48-source-r2/result.json) 正常源码61项主门及3个实际审核面板通过，包括cue48末词、同文局部三源卡与模型分歧卡，零新推理/模型调用。此处111/r2为中间记录；最终置信度修正115+37、source-r3 61+3、组合候选NEW48 67+3正常窗口均通过，详情与原件仍保留。

## 2026-10-05 当前GE43术语服务与时间域映射

`studio_glossary_service.preview_glossary_correction` 从当前可编辑 cue.text 及按实际时间范围投影的原 ASR evidence 创建独立文字 job，使用当前选定 snapshot 复用生产 request builder、安全裁决和差异预览。`PreviewBinding` 在后台完成及实际应用两次检查工程对象/ID/revision/文本、时间、身份与媒体指纹；返回的未编辑原稿不成为撤回人工修改的建议。`apply_occurrences` 通过一条 `BatchReplaceTextCommand` 写入权威文本和 review lineage，保持原 ASR evidence、位置和剪辑，保存和导出消费同一结果。

词映射优先使用 `cue_words` 已投影到当前 cue 时间域的 AlignedWord，不能用原ASR源时间过滤剪辑后的cue。`term_word_overrides` 保存 `time_domain=cue` 和来源 alignment；原词越出当前cue外边界时仅裁剪派生外边界并记录 `word_bounds_clipped_to_cue`，不发明内部声学锚点。拼写/长度修改始终是 `term_local_mapping`，其中的词列表是派生的、从不使用；2026-10-10 起 `cue_words` 把当前文字重新对齐到字幕自己的实测字或证据，替换段沿用原发音整段时间（`derived_term_source_span`，内部不可切），对不上时才返回 `term_local_mapping_requires_acoustic_alignment`（ADR 0101）。原证据和原 caption receipt 保持；没有有效当前域词时记录空词与明确待对齐原因。

隔离脚本 `tmp/five-fixes-20261005/ge-studio-preview-replay.py --output <fresh repo/tmp directory>` 用实际GE43不可变副本和原revision51/86有效词快照，把保留的处理段22/37/38提案映射到当前cue20/35/36（显示15/30/31）。最新同句/同批反证门 `ge43-service-r9/result.json` 63个检查通过 production preview/correction API→3处差异→单次undo/redo→save/reopen→正常43cue SRT/ASS读回。r8末项input SHA失败因用户另一工程人工编辑增长pending-learning journal，6项变化经只读 `concurrent-learning-audit.json` 证明external_only=true、原evidence/accepted状态保留；该journal不属于本次confirmed输入，tmp脚本改核保全snapshot、live外部变化单列，不回滚、不改生产。保护口径48项原样+1项外部人工更新，confirmed learned_game_terms/GE/日常保持；r6/r7/r8旧服务记录保留。

三条分别为“再往→在往”和两处“stu→Stew”，采纳规则为ongoing_aspect_spelling、reference_bridge、batch_entity_bridge；后者FireRed的st仅标partial_identifier_only，未伪造完整声学票。每目标的非空当前域词流、完整文本、scope端点、裁边回执与派生pending均实测，人工CHICHOO12、所有原位置/时间/身份/ASR及confirmed库SHA保持。此脚本模型adapter返回明确标注的retained proposals；43个checked IDs是重放响应覆盖，不是新模型检查43条。Qt QApplication+生产StudioSession通过最小非可视page facade执行文本事务，不作为正常Studio术语差异窗口或新GPU/联网验收；r9是实际最后服务记录；service-r10/gui输入6与build-r7未执行。最终组合候选用r9同字节owned副本及派生路径重绑，正常术语预览30门通过，无新推理。

## 2026-10-04 外部工程入口与启动页

`external_open.py` 在入口处区分工程（`.2byteproj` / `.2byteasrproj`）、字幕（`.srt` / `.ass`）和媒体。冷启动 argv、已有实例的 socket 转交、启动期间收到的请求及主窗口拖放共用 `DesktopIntake` 的有序队列；工程直接进入 `open_studio_project` / `StudioReadinessGate`，不进入素材扩展名校验、探测或识别任务。字幕复用 Studio 既有导入动作，媒体继续使用原异步探测流程。gate 活跃期间后续请求排队；重复打开当前同路径工程只激活现有工作区，不重载编辑状态。

`studio_preferences.startup_page` 是既有偏好对象内的可选值，缺省 `recognition`。设置的“工程与保存”页允许选择字幕识别或工程库；保存保持该对象的其他偏好。显式工程/字幕入口优先打开 Studio，显式媒体/操作入口仍进入识别页，无参数启动才采用偏好。工程库/工程冷启动推迟识别页控件、AI 账户发现和首页模型预加载，直到用户返回识别页或进入需要该页的动作；不是先显示首页再跳转。

打开另一工程继续使用既有未保存修改 guard。载入错误、版本不兼容和取消准备保留当前工程；缺素材工程保留时间轴/文本并显示重新链接动作，不无限等待不存在的播放器或音频。源码正常 GUI 完整36工程44门已覆盖dirty **Save/Discard/Cancel**，真实E编辑/保存旧临时工程、丢弃不写旧临时工程、取消保持状态分别取证；以匹配路径的receiver完成事件判断接收，不因root sender先exit而清dirty。最终r5候选完整36工程、保存55.950秒副本及提升后实际根入口/UserChoice普通ShellExecute各独立通过同一44门，实际GUI与IPC发送子进程均退出0，交付工程SHA `16ae1bfca117f856442d47c68a13c2091db94389a30d66946adf71ffce11bbf0`保持。Save动作已有生产回读证据；dirty-save对应PrintWindow客户端黑色截图不能证明该时点的完整界面绘制。

## 2026-10-04 视频结束后的有效音频尾段

`owned_audio_tail.py` 仅在当前project/clip/source、transport epoch、preview session、rate与真实decoded音频范围一致时允许AudioEngine接管既有PlaybackClock。视频EOF不再无条件跳映射clip末端；producerEOF仍须ring/native PCM消费完成后终止。暂停/seek/clip切换/换源/变速/close使旧owner失效。暂停保存后重开在尾点READY也必须current真实video-frame-info与已解码ownedAudio，time-pos或文件存在不够。

尾段高级字幕沿原CaptionScene bitmap单前景owner，mpv停在最后视频帧不会停住字幕时间。暂停→播放等待新PCM时，有界且限定同工程/clip/source/epoch/session/rate的`AudioTailWait`保留已验证视觉回执；既有PlaybackClock的presentation hold阻止等待期间用墙钟合成进度，也不把旧paused遥测采纳为新播放成功。尾点冷启动READY还要求当前CaptionScene的cue集合/token及实际mpv bitmap应用回执，不能只根据列表选中或已排队的栅格宣称首图正确。

导出仅视频piece有限延帧在精确trim之前，每clip独立，不借前clip画面；音频/ASS/offset/rate保持。source正常36cue含55.95精确AudioClock、四点严格MPV、Save/reopen/人工保护/六SRT104门及87相关回归通过，另有真实自然播放和尾点直接暂停/恢复。最终r5正常冷启动保存55.950秒工程的首张实际HWND图显示末句“所谓的走”与timeline55.950；日志区分`AUDIO_WAIT`和新代真实PCM接管的`AUDIO`，mpv最后视频帧55.05单列，不冒充该尾点音频时刻。

最终r5在正常GUI实际导出按钮请求原60.160秒全范围，点击到可用成片21.137秒，1920×1080/60fps输出3610帧、60.166667秒并完整解码。七张实际输出PNG分别核对三组双cue重叠、55.95与56.166667秒末句、57秒及最后帧字幕清空；56.5秒后解码PCM全零，真实音频56.2133125秒后的既有静音填充未拉伸原音轨。证据在`tmp/real-use-20261004/frozen-export-sync-r5/frozen-export-summary.json`及`direct-visual-review.json`。真人听感未验；已有ASS30fps事件量化/AVTB边界保持，不声称字幕按毫秒在编码帧消失。见[ADR0084](../adr/0084-video-eof-owned-audio-tail.md)。

最终r5为0.5.0/local-real-use-20261004，SourceSHA `1ed7e508f7d52503c1f8eea44989027828fce1d937e59c34823a5255edd4789d`（1008输入）、EXE SHA `275ee603e8992380099402487219176139d253f50dc4ff0b33483688b8415d79`。源码早期15/3/2门及启动中转交15门保留在`tmp/real-use-20261004/`，不累加为最终44门：`entry-final36-candidate-r5/result.json`、`entry-saved-tail-candidate-r5/result.json`、`entry-final36-root-userchoice-r5/result.json`分别记录实际冻结候选、尾点冷启动、实际根启动器及后续IPC/真实UserChoice入口的独立覆盖和退出。实际HWND截图来自正常事件循环内PrintWindow。私有desktop的普通ShellExecute与实际UserChoice已验，真实Explorer鼠标双击仍未验，不能用API入口代称鼠标操作。时间码输入框有焦点时保留编辑数值的行为未改；root截图另见叠字绘制限制，实际位置证据取timeline与已采纳Clock，不以该框证明时刻。

## 2026-10-04 本工程已确认实体的边界

FindReplaceDialog 的查找页只有显式勾选“记录为本工程已确认实体”并应用后，才通过一次 `BatchReplaceTextCommand` 写入 `source=user_confirmed` 回执及 `manual_caption_text` 保护；这表示用户确认拼写，不表示模型听音、声学证据或新增全局词库。原始 ASR evidence、时间和说话人不覆盖。Undo/redo 同步恢复文字、保护映射及回执，保存重开保持来源。

“复核本工程已确认实体”读取回执时同时限定 `project_id` 与素材指纹（或非空匹配路径），派生独立工程若要继续复核必须显式保留同一工程身份。其他工程和不同媒体的回执不能传播。候选遵守当前/选中/全部范围与字幕锁定；用户明确应用后的文字进入人工保护映射，后续 AI 不得以原始稿回退覆盖。Latin ID 边界包括数字和下划线，`So` 不匹配 `Somebody` 或 `So_player`。同一个 alias 有不同已确认写法时，整项跳过并明确提示，不能按历史先后静默选择。

候选只在用户预览并勾选后一次应用，关闭预览没有修改。共用 `PreviewBinding` 指纹包含工程对象/ID/revision、cue 文本/时间/身份，以及主素材和素材图的路径/指纹；人工修改、重新链接媒体或换工程都会拒绝旧预览，普通词库预览沿用该过期检查。

`tests/test_project_entity_confirmations.py` 8项及既有`test_terminology_studio_preview.py`8项共16项通过。正常Studio的`entity-confirm-source-r3/result.json`与r1冻结`entity-confirm-candidate-r1/result.json`各17门及实际HWND截图验证了显式勾选、范围、取消、过期拒绝、单次undo/redo、生产Save/读取重开和原ASR/时间/说话人保留；相同覆盖不累加。fixture是合成文字与隔离素材身份，新增模型调用0，不作为识别准确率证据。

最终r5的`ai_providers.py`、`cli_schema.py`、`polishing.py`、`correction_safety.py`、`asr_provider_snapshot.py`、`caption_arbitration.py`、`project_entity_confirmations.py`七条AI/实体代码路径与r1逐字节等价，`llm_config.py`仅四个ASR入口/显示/密钥范围函数改变；证据在`tmp/real-use-20261004/ai-code-equivalence-r5.json`。全35条Grok真实生产请求成功证据来自r1，最终r5继承准确代码路径，不冒称本次r5又请求了一遍，也不把代码等价称为独立r5实体GUI重测。MAI2.1就绪、缺失叠话和模型仍未识准的姓名另列开放。

2026-10-04 当前35cue选中校对续验：现有Grok生产preview读取81规范词/零别名，全量首20超时、末15成功无建议；一次selected cue12/16真实成功采纳S0pp。离线正常GUI只把SHA绑定的实测GlossaryReviewPreview经后台完成信号送达，不替换service或安全逻辑，明确模型0/其他33未新检查。实际选中2、取消、人工编辑过期拒绝、单次应用/undo/redo、保存重开、原ASR/时间/说话人和五SRT一致已验。独立UUID f582666f…带parent8089…，只包含这两条修改；原任务AI/联网统计不被伪改为全量新通过。实际根日常入口打开并导出该副本通过，折/So仍待听音；[回执/副本/范围](../../releases/local-completion-current-20261004/README.zh-CN.md)。

### 2026-10-04 实际工程重叠与短 ID 复核

任务副本保留原 31 段 ASR 与完整 32 cue 时间轴，人工本片确认的 Zhe、S0pp 及公开资料支持的队名/品牌修改带独立来源边车；没有新增缺失台词。普通中文“折”不做全局替换，完整单字分词音译仅作为弱候选保留待检查。短 Latin ID 的模型补丁只有在同 cue 有界 MOSS 完整名字和至少两条邻段重复同 ID 支持时才可采用；若删除名字后的“了”，必须与仅规范 ID 后的 MOSS 全句相同。跨说话人主稿保护与 USER_EDIT 保护继续生效。

正常 Studio 入口的 opt-in `overlap-review-real` 验收只读取外部 data plan 与任务副本，QTest 输入 10/12/12.45/13.7 秒，检查实际 mpv 时刻和活跃集合分别为 6、7、7+8、8+9，重叠场景核对每条 rendered ID 与真实合成截图；使用 HWND PrintWindow 和 mpv window 截图保留像素，不依赖私有 desktop 的 WGC。随后实际保存、重开、验证原 ASR/人工文本不变，并通过生产导出器核验合并与四份分轨 SRT。源码 r3 已通过 93 项检查和正常 GUI 退出；冻结候选和根日常入口分别也通过93项检查，各自正常GUI退出；根入口另保存启动器与实际GUI的独立exit0。


2026-10-04 31→32真实副本验收：按original_text精确owner/span将31段结果映射32cue（segment12拆两cue），邻接evidence_refs不作文字归属。任务人工/公开编辑先用既有BatchReplaceTextCommand词映射＋SetCueFieldsCommand(USER_EDIT、无learning observer)组成独立撤销宏，来源sidecar区分human/agent；实际正常日常入口再仅回放5个实测AI采纳补丁，4个既有人工文字不被无编辑原稿覆盖。32项原生检查和完整32cue/五SRT只读核对通过，schema/时间/说话人/原ASR保持，9cue词戳为派生；无需新32cue调用、生产代码或工程契约变更。见[完成计划](../exec-plans/completed/2026-10-04-valorant-all31-reverify.md)。

2026-10-04 当前词库 AI 预览：FindReplaceDialog「应用术语库」复用 production correction API、ProviderSnapshot 与确认词安全裁决，读取 original_text/ASR evidence，独立文字 job 不重跑 ASR 或联网搜索。后台线程携固定工程副本/选择/词库/角色配置，关闭时取消并等待结束；完成和应用均检查 PreviewBinding 与当前 snapshot digest。人工改后无结果的原始稿不能作为回退覆盖编辑。一次 BatchReplaceTextCommand 同步派生词映射和 review lineage，undo/redo/save/reopen 保留；全局 RuntimeContext 互斥拥有，防止不同工程任务交错。见[ADR0082](../adr/0082-current-glossary-review-jobs.md)。

2026-10-03 已有字幕应用术语库：既有 FindReplaceDialog 的第四页使用当前工程 glossary_ids（可以显式勾选其他库），共用 TermResolver；预览固定词库内容、工程对象/ID/revision/文本及时间/身份指纹。切页、改词库范围、改文本或换工程后旧预览拒绝写入。一次 BatchReplaceTextCommand 同时修改最终 cue 文本、派生 term_word_overrides 与工程库 ID，undo/redo 一并恢复；MutationOrigin.SYSTEM 不冒充人工学习。原始 asr_evidence 不覆写；拼写/长度派生时间和 degraded/estimated 依据不因下一次 case-only 编辑升级为精确声学依据。真实生成媒体预览、保存关闭重开与四格式/分轨导出一致；详见[完成计划](../exec-plans/completed/2026-10-03-terminology-cli-effective-chain.md)。

2026-10-03 新建空工程：caption_continuous_segments 对总时间长度≤0的分组直接深拷贝保留，避免合法零时长 identity 占位段触发 Fraction(0, 0)；有时长剃刀兄弟段仍用同一精确整数毫秒仿射验证。projected_cues 的源/时间轴域及既有 empty/identity 分支保持，未改变工程格式、媒体图或原 cue。新建、保存重开、连续新建和既有空工程重开已经过源码与日常冻结实际入口验证，详见[完成计划](../exec-plans/completed/2026-10-03-blank-project-fraction.md)。

2026-10-02 工程36修复：E在mapped播放路由把PlaybackClock的素材时间按当前活动VideoSegment转换为工程时间，再查询投影cue索引；保持重复素材段、倍率及已打开编辑事务的身份，沿用ADR0078的空白/轨道优先规则。静态字幕压制在实时预览追加分支之后，把完整filtergraph写入临时UTF-8文件，使用FFmpeg9的`-/filter_complex`读取；临时PNG改用子进程工作目录中的短文件名，其他文件输入保持绝对路径。179字幕的实际启动命令约4.3K字符，原超长命令的Windows206已复现。相关源码回归及工程36整片2560×1440/30fps、AAC、18644帧解码通过；冻结验收记录见[本轮计划](../exec-plans/completed/2026-10-02-project36-edit-export.md)。

2026-10-01 Mac播放器适配：`create_preview_controller`在Darwin返回Qt QMediaPlayer/QVideoSink真帧内嵌控制器，在Windows保留独立mpv.exe/HWND/JSON命名管道。Mac控制器不创建QAudioOutput，既有PCM端点/PlaybackClock继续拥有音频；解码帧在GUI线程交给画布，BGRA字幕/特效栅格叠加沿用现有几何和完成确认。Mac仅发布单cue栅格，避免依赖mpv原生ASS；Retina物理/逻辑DPR只换算一次。保存/复制/粘贴/撤销/重做使用Qt StandardKey，Q/W/E保留已有文本焦点保护。Windows独立headed真帧28项与56定向测试通过，未代替Mac冻结应用或完整Studio音画验收；原生结果见[分层状态](../deployment/macos-validation.zh-CN.md)与[ADR0081](../adr/0081-macos-video-sink-and-managed-runtime.md)。

2026-09-30 支持入口后续交付：局部 `_SupportCard(DialogSurface)` 使用主题 surface_elevated/surface/accent_soft/selected/panel 令牌组织相近色，不改全局弹窗主题；标题左右占位对称，标题/三段正文/底部操作组居中。现有 refresh_theme_palette 热切换继续生效。支持审计沿用 opt-in acceptance 边界，统一源码/冻结/根启动器，并等待实际GUI正常退出。新版EXE已进入日常 `dist/2ByteASR`（support-daily-20260930），旧目录 `dist/previous-support-20260930/2ByteASR` 保留；下段首轮“源码交付”状态由本条覆盖，Setup未重建。[居中与日常验收](../exec-plans/completed/2026-09-30-support-polish-daily.md)。

2026-09-30 自愿开发者支持入口：`MainWindow` 在检查更新左侧放置小型主题按钮，工具栏按实际翻译和可见控件的 sizeHint 决定紧凑图标模式，仍保留原 1050 逻辑像素下限。`support_entry.py` 使用现有 SpringDialog/DialogSurface 和 bind_text；支持窗口单例、非模态，确认窗口仅阻塞所属窗口，取消为默认焦点；打开/关闭不导航、不操作识别或播放器。两个固定 HTTPS 仅点击时由 QDesktopServices 交给系统浏览器，无网络预取或支付状态。永久关闭复用主题同一 `QSettings("2ByteASR", "2ByteASR")` 的 `ui/support_entry_hidden`，缺省 false、版本/工程无关，单键同步并检查 status/readback；失败恢复缓存、保留入口并显示 QMessageBox。不存在恢复、再次提醒或替代入口。详见[实现与真实入口验收](../exec-plans/completed/2026-09-30-voluntary-support-entry.md)。本轮为源码交付，EXE/Setup 尚未重建。

2026-09-30 三语显示层：同一 i18n 资源包含英日各3816项；`TranslatedText` 保留源词条和参数，`bind_text` 独立绑定 text/tooltip/placeholder/只读面板等属性。动态回调更新绑定，普通参数、字幕和用户名称不自动翻译。语言切换广播 Qt LanguageChange、刷新常驻页及自绘，combo 阻断业务信号并保留 ID，工程库渲染签名包含语言。默认工程名仅依来源类型/编号生成显示，旧名保守识别，显式重命名保持原文；无磁盘批量改名。品牌为 2ByteASR + 兔白字幕 / Subtitle Studio / 字幕スタジオ。模型卡长文案空间不足时恢复按钮换行；顶栏状态单行省略并保留完整 tooltip。具体边界见 [ADR 0079](../adr/0079-language-neutral-ui-presentation.md)。

2026-09-30 首页工作台入口继续使用原透明绘制。StudioEntryCard 在 show 时立即刷新、可见时每1.5秒读取小型 recent 元数据并比较封面mtime/size，hide 停止定时器；未变化不解码。按最近打开顺序选有效工程，优先工程目录 preview/project-cover.jpg，其次 recent 的绝对/相对 cover_path；无有效工程或封面丢失清空旧图。只读，不创建工程或更改配置格式。进程内验收覆盖异步生成、同路径替换、相对路径、缺失工程与首页/Studio切换。

2026-09-30 用户可见品牌统一为兔白字幕：Studio入口、空工程标题、返回/工程库/保存提示及对应语言词条保持同一正式名称。包名、数据键、工程格式和路径不变。主窗口品牌保持原图标，中文27px/800，无竖线；小于1050逻辑像素时保留完整品牌，将导航改为图标，并在语言切换后重套紧凑布局。Studio保留自身顶栏，不强行显示主页顶栏。

2026-09-30 品牌与默认外观：`ui_theme.DEFAULT_THEME_KEY` 为 `grape`（深葡萄紫 / 酒红），主题持久键不变，已有有效选择不迁移。应用设置缺失值使用同一默认常量。真实主窗口顶栏统一并列 `2ByteASR  兔白字幕`，中文 27px/800；去除分隔线，保留 10px 布局间距与现有窄窗行为。源码正常入口/隔离 QSettings/私有 Windows desktop 已验证；日常 EXE 与 Setup 未重建。

2026-09-29 工程库数据边界：studio_data_root/project_library_root遵循RuntimePaths用户根及显式工程偏好；首页最近工程可在Studio懒加载前读取持久记录。索引读取/格式错误和目录扫描异常显示原因，不默认为空库；损坏索引保留，只读扫描工程，扫描有警告时不回写索引。真实工程副本保存重开已验，原82文件不变；最终新冻结版日常入口与重启尚待验证。

2026-09-29（覆盖下段旧E规则）：E经`resolve_playhead_target`解析投影后的工程时间，半开区间当前cue优先、间隙取最近结束的可编辑cue，活动轨/显示顺序/ID稳定排序。session分别保留clock target、observed identity、手动选择；非文本Esc/空白取消清有效选择且记录已观察ID，同目标刷新不反选，下一目标/主动E/显式seek恢复。`review_edit_lock`固定本次编辑身份，轻量clock同步不水合编辑器、不抢焦点，提交重验ID及锁，关闭工程取消会话。Q/W仍用explicit_edit_target，与E职责分离，follow只控制视口。

导出`ExportAffixCombo`分别保存精确当前值与20条MRU；只有editingFinished/Enter/选择/确认才记录，空值有效；`render/affixes_v1`缺失才迁移旧偏好，基础名按工程/媒体身份分开存。字幕与视频共用output_basename，字幕说话人标签消歧保持。完成图JPEG显式用全幅yuvj420p，不改视频编码。工具页固定五个稳定ID，旧检查索引回退样式，其它旧索引保留页身份；删除检查UI与安全修复回调，只保留字幕列表风险/复核所需QC，无自动修复。见[ADR0078](../adr/0078-playhead-edit-target-and-export-affix-history.md)。

2026-09-28 字幕编辑目标与分页：`StudioCueController.explicit_edit_target`复用手动选择保持标记、稳定cue_id和视频/轨头上下文。明确字幕选择的Q/W通过既有set_timing命令设置播放头边界，单选/锁/50ms/映射预检；无明确字幕目标才进入下述视频多轨波纹。E优先该目标，无目标再查播放头，正常编辑复用review编辑锁，跨字幕播放后仍提交原cue。列表点击和时间轴选择都明确持有目标，主动清空/换工程释放；文本焦点仍优先。`WaveformTimeline.page_playhead`在follow关闭时按实际内容边缘只做越界左对齐，复用visible_start、滚动条与时间像素映射；尾部空白不改工程时长，拖动滚动条优先，分页不清选择/焦点。源码51项真实键盘和自然播放检查通过；冻结入口结果见[验收计划](../exec-plans/completed/2026-09-28-moss-cue-edit-paging.md)、[ADR0077](../adr/0077-explicit-cue-targets-and-speaker-identities.md)。

2026-09-28 通用片段与按住预览：`preview_clip_edit`复用编辑事务预检，在不提交工程/undo的情况下返回视频、音频、组与序列快照；`WaveformTimeline._update_clip_drag`统一吸附/落点/波形绘制，源峰值按裁边与速度映射取窗。跨轨碰撞/锁整组拒绝；解除关联不补造新音轨；AudioClip的rate/gain作为可选字段保存。拖动尾部可扩展临时视口，Escape丢弃。`MpvCanvas._reconcile_position`先将mpv源秒映射到工程秒再比较EOF，源102秒不能被15秒工程钳制。按住截图、自动滚动和深源导出证据见[活动计划](../exec-plans/active/2026-09-28-universal-tracks-speaker-quality.md)。

说话人显示统一经`speaker_names`持久化于已有generation_metadata，旧自动NEMO名迁移，id/cue归属不变；恢复界面不再按说话时长重新编号。管理器/列表/轨道/新导出共用StudioSpeaker.name；新任务未知身份为UNASSIGNED/待确认，旧S00不推测合并。见[ADR0076](../adr/0076-clip-preview-and-speaker-presentation.md)。

2026-09-28 纯音频：audio_graph 使用素材 has_video=false 标识 audio_only，不从 V1 名称推断视频存在；图签名包含视频元数据。FFmpeg→独立 Qt QAudioSink 的时钟反馈必须校验 transport_generation，不能拿解码环自己的 generation 确认 seek。原 MP3 副本经源码/最终日常EXE正常入口1x/2x、暂停继续、双向seek、重开/切工程验证；两入口各24项初验、两次重启各15项，时间轴各37项。最终EXE目标音频PID101832的WASAPI进程回环有有效信号（1x RMS0.001407336，2x0.000601412），当时系统会话未静音、音量0.04；源码PID95968会话静音、同为0.04，回环仅±1LSB底噪。未改系统设备/音量；内部PCM、Windows输出与物理听感分层，后者未验。

## 2026-09-28 视频轨编辑事务与作用域

`studio_clip_edit.ClipEditCommand`共用于V1/V2主体移动、两端裁边、剃刀/Ctrl+K、Q/W和间隙闭合。先在分离的graph/sequence上校验视频锁、真实链接音轨锁、受影响字幕锁、源边界与同轨碰撞，再以一次RuntimeState事务发布视频、音频、主序列和投影失效；一次手势只有一次Undo。主轨保留原VideoClip的变换、效果和声音属性。序列lineage进入不可变快照，拆分/撤销用素材身份与实例祖先映射，不在不同素材间套用源毫秒。

Ctrl+K/Q/W 的作用域是播放头覆盖的全部未锁视频轨，与旧选择无关。Q/W 取最近有效视频边界形成单一工程区间，全部未锁视频轨按相同区间裁切和前移；真实链接音频只跟随一次。鼠标普通 Delete 保留间隙，单轨有限空白 Delete 仍只闭合该轨空白。锁定轨禁止选择可删间隙、移动、属性/增益修改和删除；链接锁冲突原子拒绝。文本输入仍优先消费文字快捷键，独立音乐和未知归属字幕保持原时间。

鼠标视频临时预览与最终提交共享同一组整数毫秒边界；8逻辑像素吸附阈值经当前视口变换，1.5倍退出阈值，支持零点、播放头、同/跨轨边界与标记。排除自身及真实随动组，统一位移保持时长，落点须满足源边界/同轨冲突规则。窄片段选择最近裁边；变速切割和区间内裁边按已提交源/工程端点做有理数插值，避免连续舍入移动尾端。

原始cue保持人工文字、样式、说话人和源时间。旧源域字幕继续匹配`project.media`；识别结果继续匹配捕获序列中的实例及 lineage。V1 实例移出时，以既有 studio_state 的可选 `caption_bound_clip_ids` 记录已知归属，派生字幕序列同时读取该实例及拆分后代；Undo 和保存同步标记。未关联的 V2 和捕获范围外字幕不按重叠猜测归属。旧工程不需要迁移，识别选区、预览和导出继续共用 graph 与字幕投影，见 ADR0074。

`DeleteTrackCommand`复用字幕锁预检并同步使投影索引失效；I/O按剩余工程范围裁限，播放头按全工程时长裁限。播放重定位在事务结束统一提交，剃刀保留当前画面而不seek。Windows同步空白覆盖帧使用独立`-sync-`文件名，避免截断后台overlay工作线程持有的mmap文件。

V2↔V1 跨轨移动共用 ClipEditCommand，保留片段 ID/属性/速度，真实关联音频迁移到目标组；多选按同一 delta，碰撞整体拒绝。菜单支持接到 V1 末尾。删除空视频轨时，原组内独立音频仍保留。

播放终点取全工程 graph；源 EOF 仅触发下一片段/空白交接，I/O 不隐式裁限普通播放。V1 画布时钟保持源域，V2 映射为工程域；异步 load/seek 显式记录 requested_project_ms，新的定位优先于旧 pending 请求，工程初始载入不向上一工程映射发布位置。V2 的解码源定位不被工程时长钳位；等待加载/缓冲期间换源保留播放请求，而非复制暂时暂停的观察态。到真正末尾暂停，迟到的源心跳不能清除终点状态，再点击播放才从零开始。

`studio_speech_cut` 用当前 AudioGraph（多源、源范围、倍速、增益、静音/Solo）渲染本地 PCM，再调用已有 FireRedVAD 运行库。30s 分块加重叠、真实处理时长、可取消；模型外延关闭，用户每侧保护只应用一次。默认智能 1.0s/每侧0.20s，保留旧静音模式。字幕只作额外保护，无字幕也可直接检测。候选可排除/试听原声音与压缩后接缝，检测不修改工程，批量合并区间从后向前提交一次 Undo；过期工程、取消、重复应用均有请求围栏。混合轨保守保护全部人声，不声称具有主播身份分离。

## 2026-09-27 小屏窗口与弹窗边界

共用SpringDialog按实际所在屏幕工作区和父客户区限制Qt逻辑几何；恢复旧窗口位置、父缩放和可用区域变化重新约束，避免二次乘DPI。设置/模型详情/进度使用可滚动中间内容与固定底部操作，明确X、标题拖动、角落缩放；普通遮罩外侧关闭吞点击，未保存修改显示保存/放弃/继续编辑，子弹窗与交互控件不当拖动区。关闭任务视图不等于取消，后台任务保持可重新观察。工程库和工坊窄窗口收缩/重排，i18n绑定改唯一token并在控件销毁时清理，避免反复开关后文字串位。r9真实安装版宿主337项、原VM300%/Qt1213×583的337项及原生鼠标保存/拖动/缩放/关闭通过；指定DPI矩阵6/9通过、3组合系统未应用，明确NOT VERIFIED。见[实测截图及显示记录](../reports/archive/2026-09-27-installer-models-small-screen-qa/README.md)。

## 2026-09-27 工程关闭的原生像素清理

`CaptionBoundaryPublisher` 可直接写 mpv slot 1，GUI 活动层集合不是播放器像素的唯一事实源。`_close_project_session` 先关闭 scene/cache 并 revoke 高级预览；`enter_empty_playback_state` 停止 boundary/web 发布、推进视频 epoch，然后 force 清除全部保留 slot。force 不再因 GUI 未登记而返回。AdvancedLiveCanvas.clear 同时丢弃内部 source/snapshot 和图层缓存，工程关闭尾部作废异步 LIVE job，防同 cue id 复活旧像素。`AssCompileActor.invalidate_cache` 按工程会话隔离内容，防复制相同 project_id 的 ASS 复用；旧在途编译不回填新缓存。数据契约未变。见[ADR0072](../adr/0072-project-pixel-lifetime-and-frozen-setup.md)。

## 2026-09-27 采用即应用、主题整体缩放与本地精修

`studio_theme_draft` 在明确采用就绪候选后开启自动绑定，仍经过当前目标、不可变版本与渲染校验，提交普通可撤销命令。`theme_application_ui` 从当前 cue 的实际主题推导状态，使换选、Undo/Redo、重开与重试不依赖旧 APPLIED 标记；主应用按钮独占整行，注明目标范围，失效目标支持重新选择后校验绑定。

`selection_geometry`、`studio_position_overlay`、`studio_canvas_edit` 与 `studio_style_controller` 让网页主题手柄缩放完整对象，复用 `web_placement`，不把手势写成字号覆盖。以手势开始时的可见包围盒中心为锚点，拖动过程冻结当前栅格并预览变换，结束后重新渲染；移动在已有位置上累加。数据契约保持不变。

`caption_proxy` 将既有透明 PNG 缓存扩至无 stage、无自主 CSS 动画、有显式 MotionSpec 的纯 cue 主题（最长15秒）。播放用30fps缓存，选框几何和离帧网格精确暂停仍走 HTML，缓存准备进度与失败回退可见。正文和放置改变使缓存身份变化；导出仍渲染完整源码。`theme_local_polish` 提供显式本地修订对话框：正文静态倾斜、银白金属字面、入场回弹分别可选，保存原稿/修订稿/回执，校验后可撤销应用。

默认保持可编辑对象，不自动冻结为MOV；已编码透明ProRes4444作成本与alpha对照。连续捕获和跳转可能有少量clip边缘抗锯齿差异，不能宣称逐像素相等。身份、缓存边界及取舍见 [ADR0071](../adr/0071-editable-theme-scale-and-general-cue-proxies.md)。

## 2026-09-27 主题任务预算、真实进度与通用动作

普通 AI 按钮经 `studio_ai_flow` → `caption_creative_pipeline` → `authored_generation` 传入同一个 `DesignTaskBudget`。参考检索起即计算绝对时限，规划、实现、传输重试、缺失分节补全、结构/渲染修复共用默认两次额度；队列等待和 provider execution 使用剩余时间。DeepSeek 实现源码和补全显式发送关闭思考字段，不能依赖 JSON 模式。`design_recovery` 的本地渲染也受总时限约束，超时不会误标用户取消。

`PublicProgress` 区分本地存活、网络/心跳、公开摘要、正文和本地作品。真实正文增量持久化，批量刷新公开回执；隐藏推理不落盘、不展示。无公开摘要明确提示不可用，界面计时不伪造输出时间。`candidate_scheduler` 只汇总候选事实；工作台每秒显示累计/剩余时间、最近正文和恢复次数，失败/取消后停止“处理”文案并提供产物对应操作。详情折叠且保持人工滚动位置，单候选宽度有界，静态帧先于完整动画发布。

`authored_prompt` 和补全提示不再给普通主题注入 CRT/冰/Noita 组件配方。艺术建议按主题引用，技术契约单独约束内容、透明、资源、选择器及共享时钟；合法 GSAP 内置缓动保持，不开放任意表达式。完整输出保留字体 appearance，中文真实渲染检查使用 1px 测量舍入容差。

通用 MotionSpec v2 的退出段保留 45ms 清场余量，Python 调度与 `webThemeMotion.js` 一致；已认可 readable-pixel 时长策略保持原值。逆向 seek 重建根层绘制状态，避免相同 DOM 的旧裁切栅格残留；预览/Studio/导出继续共用一个 GSAP 时钟。两主题的 1.4/2/6 秒矩阵及普通 Studio 采用保存重开导出验证见对应计划；本地修订作品明确与模型原稿分列。决策见 [ADR0070](../adr/0070-shared-design-budget-and-honest-progress.md)。

2026-09-27：候选工作台通过 `refresh_theme_palette` 和 `candidate_controls.workbench_qss` 使用当前应用语义色；中性作品预览底色仍由观看选项控制，作品源码配色不随应用换肤。PNG播放器及旧GIF默认循环，状态由实际播放器统一驱动图标；作品点击暂停/继续，SeekSlider鼠标按下立即暂停并按绝对坐标定位，程序帧回填阻断信号。选段按真实帧时间限制循环，列表状态刷新不覆盖手动暂停。项目skill/随包指导统一主题先行，`design_guidance` 对Zelda四别名加载版本化指导并保留SHA；`authored_prompt` 对新作和整稿修订发送新规则，严格局部微调仍保护既定HTML/字体/颜色。示例仅普通HTML/SVG/MotionSpec归档，未作为自动替换或生成失败fallback。独立EXE验证、来源与边界见[本轮计划](../exec-plans/completed/2026-09-27-candidate-theme-identity-motion.md)。

2026-09-26 Noita与透明代理：`caption_noita`通过`caption_components` v8一次展开为既有WebTheme/GSAP MotionSpec；`caption_reference_*`/`authored_prompt`/`design_guidance`及随包`noita-caption.md`提供实际来源与可用参数，Noita优先于反例“冰”的词路由。`caption_proxy.CaptionProxyStore`仅给Studio已采用Noita纯cue启用：独立后台renderer生成30fps PNG，15秒/8队列/512MiB盘/32MiB内存，逐帧SHA+完整manifest原子发布，键含源码/字体/运行时/文本/时长/位置/尺寸/质量。`LiveWebPreviewWorker`优先按工程cue时钟取代理帧并保留内容/配置/clock generation发布保护；缺失回退HTML，取消后新owner可重排缺失任务。暂停精确帧/选框继续HTML，导出原始全层源码，工程不记录缓存路径。`with_quality`只派生Noita展示副本：草稿关闭尘粒/纹理，标准少两粒，完整原样；`studio_advanced_flow`将640/960/1280质量纳入配置身份并重建worker，存档不变。见[ADR0067](../adr/0067-editable-caption-source-and-disposable-proxies.md)。PNG代理是基础版；无跨进程预算协同/自动盘驱逐/任意stage主题缓存承诺。

2026-09-26 冰中封字：`caption_components` v7路由到新版`caption_ice`，v6固定`caption_ice_legacy`。共享坐标冰体/字面/壳在同片内生成，材质/动作可执行契约由`caption_effects`进入真实实现提示，分节解析后仍保存普通WebTheme，不因重开更新组件。MotionSpec v2允许wiggle/minCueMs（总轨上限64，breathe仍8）；GSAP驱动属性setter以规范微秒时刻采样固定seed连续噪声，保留`seek(t,true)`、注册与context清理，不增加ticker。独立布局/微动/短颤/片组wrapper避免placement争用。短cue省略次要事件，尾编码帧清场纳入电影检查。恢复普通字幕在`_revoke_advanced_preview`先停旧web worker并撤销发布权，`AdvancedLiveCanvas.revoke_publication`使已隐藏canvas也释放slot；无配方时renderer routing接受空payload，旧快照/晚帧不可继续抑制mpv普通ASS。见[ADR0066](../adr/0066-encased-material-and-deterministic-wiggle.md)。

2026-09-25 字幕本体与首帧：候选卡、详情、放大、长短动画默认中性底字幕；完整视频叠加是辅助切换。`authored_preview`保存透明detail与neutral subject，`theme_direction_preview`从同一透明帧序列取全程alpha包络，固定裁剪，避免逐帧尺寸跳动；上下文编码失败不抹掉主动画。指纹覆盖两层预览实现，旧回执失效只触发本地重建。`studio_ass_flow`的ASS投影剔除Web/Remotion事件以关闭PTS抢先跨边界的普通字；高级所有权等真实像素时为NONE，Qt镜像发布和迟到回调均拒绝Web，多cue失败只隐藏失败作品，保留普通cue/健康同伴。预热未取消，原工程不变。`caption_ice` v6提供厚冰切面、局部霜裂、实心冰刻字和三阶段结晶/冷光/裂散；所有动作复用工程时钟。`caption_reference_catalog`保存四个作者源码/README阅读及明确转译，`material-caption.md`指导冰/火/金属/木刻/CRT从材料、结构与形成过程设计；新规划与方向自动补完共用路由。依据见[ADR0065](../adr/0065-authored-first-frame-and-subject-preview.md)。下方“叠加预览优先/普通镜像占位”为旧策略。

原生恢复也需释放本地图层账本：边界发布线程已移除过期像素时，`MpvCanvas.remove_compositor_overlay`不再省略同cue的active集合/会话epoch清理；仅跳过重复原生IPC。迟到旧cue不得清除新cue记录。否则防闪debounce把已消失的特效视为仍存在，GUI期望visible=true却无法恢复libass。审计同时检查mpv真实sub-visibility、sub-text与直接合成截图。

2026-09-25 持续生命与自救：`caption_living_motion` v5把独立transition与字面typeEffect组合；`MotionSpec.sustain`仅限v2带durationMs的breathe，由Python/JS整数微秒窗口推导有限repeat，工程时钟负责暂停/seek/导出，≤700ms稳定阅读不变。`design_recovery`保存分阶段不可变哈希文件及原子索引；`artwork_recovery`新增带身份的半截HTML尾部续写及仅缺参数分节补全。`authored_generation` v3每候选自动补完/技术修复共用一次额度，原总时限内预留最多90秒；方向空缺可单独紧凑补完一次，手动恢复不递归追加请求。取消/认证/限流/输入预算不重试。渲染器已诊断瞬态故障一次本地重建；失败卡片的继续/补实现/重建预览/从说明重建语义独立。`saved_theme_tasks`与继续路径接受v3任务。所有身份、安全、哈希与实际预览门保留。协议理由见[ADR0064](../adr/0064-living-motion-and-bounded-completion.md)。

2026-09-25 搜索与字效恢复：`caption_reference_search`在新规划前有界查询、核验官方正文，保存相关性过滤/来源哈希/失败与回退事实；恢复继承原回执。`caption_type_effects` v4在已有五轴UI上增加CRT字内栅格、倍率立体字、foil字面与主题收束动作，仍用同一MotionSpec v2；浅底自适应深字，关键词色轴保留。`artwork_recovery`以原token和哈希保护完整分节前缀，仅补缺失后缀；完整工件零调用复验，零正文显示无可恢复源码。`authored_preview`主动画验证成功后，短片/接触表等补充失败为独立警告，不抹掉主证据；身份、安全和采用指纹门保持。详见[ADR0063](../adr/0063-caption-reference-and-source-recovery.md)。

2026-09-25 Balatro与概念化UI：`caption_style_reference` 将 Balatro/小丑牌/赌场纸牌/传奇卡牌映射到经实际读图的版本化图册、来源与观察；运行前校验类别/资源哈希，保存原附图顺序，非视觉提供商只收观察文字并记录事实。`design_guidance`/`authored_prompt`/`caption_material_direction` 强调框体、字面、重点字组及完整三阶段，抽象不再等同无框或抽象画。`caption_card_ui` v3 的结构/材质/文字/关键词/动作五轴一次展开为现有 WebTheme 与 MotionSpec v2；三稿按结构/材料/关键词/动作检查差异，失败不替换成本地样例。已有v1/v2和已保存源码不迁移；恢复候选数量/模式来自原任务，已有源码不重新展开。预览同时保存长短连续电影、清场与多帧证据，审美仍由实际图像/播放检查；来源区分真实新组件定义、完整源码、历史响应、本地fixture。参考资产与两份新指导纳入Build Truth身份。见[ADR0062](../adr/0062-reference-led-caption-ui.md)。

2026-09-25 抽象字幕机制（源码）：普通AI设计默认1稿，可选一次轻量请求的3份可运行组件草案或有界并发的3份完整稿。`caption_components`将独立布局/框/字面/动作轴一次展开为同一WebTheme源码；源码扩展与组件模式互斥，分节协议不变。MotionSpec v2由现有GSAP编译器根据真实字组展开错峰，短cue按阅读优先配置，强调目标可缺省；终点清场保留，未新增播放时钟。`candidate_scheduler`协调独立候选与取消，`design_timing`记录实际请求阶段；自动修复默认0，不隐式调用付费图审。候选全画幅游戏叠加预览优先、长说明折叠、技术可用不等于审美接受。浏览器/字体缓存共享，DOM会话与预览指纹独立；实际字体回退有明确提示。详见[ADR0061](../adr/0061-abstract-caption-components-and-motion-v2.md)、[本轮计划](../exec-plans/active/2026-09-25-abstract-caption-generation.md)。未打包或替换既有EXE。

2026-09-25：AI实现与源码修复使用 UTF-8 分节工件，程序拥有业务包装/ID/序列化；短方向仅 name/design。外层 CLI 事件、终态/消息归属、沙箱、动态正文与工程时钟继续保留。材质/配色元数据不再驱动源码格式返工。详见 ADR 0060。说话人管理保留匿名/未知待确认标签，显式主播选择可撤销、保存和分轨导出；重新识别入口明确替换影响，缓存重建不冒称模型分析。本地识别复用 analysis 流程，跳过云端校对/AI断句。本轮1次新实现成功；普通采用按所选候选独立核验，兄弟候选未完成不再拦截。首版新稿原样续到交付包并完成保存重开及6秒导出；不称为第二次模型调用。新识别结果的活跃说话人、顺序和可见性只来自本次任务；旧身份和字幕仍保留在timeline_recognition原始快照供恢复。

2026-09-24 本轮实施：词库预览使用有界纯文本详情、两行像素省略摘要、独立滚动来源与底栏；高亮、详情与勾选集合继续分离。HTML契约统一16384码点，400节点与外部资源/脚本限制保留；完整失败方向可显式本地语法恢复但原失败终态不变，继续保持方向范围。等有效倍率音轨先合并独立通道再共用atempo，避免独立WSOLA相消；每轨增益/时间映射和异倍率路径保留。最终同身份8连续案与17过渡终点检查通过，三个2×完整输出均4796808帧且原生消费到尾；不据此证明切换瞬间或物理外放听感，单轨主观音质仍须试听。两次授权中新字幕完整实现因900秒总预算超时无正文，未通过新稿预览/采用/重开/导出；旧A/C回放不代替此门。

2026-09-24 设计实现预算：Grok CLI原生Schema参数与正文重复Schema在所有预算门之前按真实transport确定性去重；Schema仍保留一份并计入输入。预算同时报告文本UTF8字节、图片占用、保留输出和估算方法，未扩大未知模型限额。规划前检查最小实现契约；保存方向继续先校验参考图哈希并恢复相同参考。各方向仍独立，真实预览与采用指纹保护保持。Nemotron/native说话人策略保留匿名轨、未知及原始归属，不自动把最长者认作主播；现有归并/撤销/保存重开/选轨导出沿用原工程契约。

2026-09-24 r5后续定向修复：网络模型列表/连接/生成使用同一CA解析策略；技术详情不占据主操作区。术语任务沿用manager，保存有序且脱敏的公开事件，过程面板默认折叠、支持查询/复制和手动跟随，正文仍独立校验。见[ADR0057](../adr/0057-public-execution-receipts-and-network-trust.md)。音频工作线程在构造时启动，不依赖先设置AV映射；解码读取保持完整浮点帧，Int32满幅转换使用float64中间值。`声音诊断`为用户主动入口，只保留最近60秒应用状态、120秒自动结束，不录音、不修改系统设备或音量。本轮未证实2×发闷根因，不把这些边界修复代替听感验收。

2026-09-23 发布阻断修复：Q/W/气口仅编辑序列，canonical cue 不移时；保留既有 source/timeline_recognition 投影和段速率。高光/气口请求携带工程、session、revision、序列与冻结输入，取消/切换/关闭使结果失效；线程保留至 finished。字幕全格式先 staging 校验后发布，失败返回精确部分回执。HTML 渲染新增作者资源校验与每页 CDP 边界，单段/分段统一入口；LIVE/档案 CSP 保留嵌入字体/纹理，禁止外链和任意本地文件。见 [ADR0055](../adr/0055-release-blocker-ownership-and-resource-boundaries.md)。

2026-09-23：普通模式 E 从公共 PlaybackClock 的 `presentation_media_ms` 查询 `state_for(project).cues_at`（序列域半开区间），暂停并选择当前可见字幕；重叠优先所选字幕轨，再当前仍活动的选择，再稳定索引顺序。空白处提示、锁定轨拒绝，复核候选和已有输入框保持原身份；画布/列表双击仍编辑显式目标。压制仅在 `_show_success` 发布回执之后调用 `export_notification`，每次提交只提醒一次；系统提示音、任务栏与可用托盘消息不抢焦点，通知失败不改变压制成功状态。

2026-09-22 四条真实路径后续：候选方向/实现/渲染修复由 `authored_prompt` 分阶段唯一组装并保存组成收据；预算、本地拒绝、远端截断、技术校验和真实渲染状态独立。已存说明恢复绑定原候选并使用当前组装器；可用同伴不丢失。`model_discovery` 的缓存与UI晚回调以接入地址及凭据身份隔离，编辑完成异步刷新，不替换用户选择；精确型号的已知能力用于输入软预算重分配。最终序列化请求字节再校验。见[ADR0054](../adr/0054-request-identity-and-frozen-cover-frame.md)。

Studio 选择封面模板先走现有工程合成取帧并冻结时间，再打开选择器；编辑副本保留模板画布和前景，通过明确背景槽承接当前帧。工具栏更新当前帧返回Studio取新帧，以文档/工程/请求身份拒绝过期结果，替换与模板应用均走快照撤销。原模板保存默认不固化此次视频截图；空轨/解码失败明确拒绝假底图。`live_web_preview` 的选框异常与播放错误恢复分开；SVG几何采用有限尺寸，避免选框失败使首播页面重载。

2026-09-22 字体后续：`font_metadata` 合并应用字体、Windows系统/用户目录和注册路径，识别集合字面；name表的中文family/style作为独立显示字段，canonical身份与别名保持兼容。`cover_font_picker` 优先中文标签、中英文搜索，存储仍用canonical family/style；空查询不会写入缺失字体。封面渲染只在进程内载入当前字体文件，不安装系统字体。`--cover-font-self-test` 仅在显式tmp隔离下运行offscreen字体/模板/PNG校验，用于冻结包和根入口核对。

2026-09-22 后续用户反馈：封面回归 **仅本地编辑**。`StudioCoverController` 的三项菜单为当前截图、新建封面、选择模板，直接创建 `CoverEditor`，不同新帧不覆盖已有窗口未保存内容；`cover_workbench` 仅保留本地编辑器别名。`LocalCoverLibrary` 复用 `.2bytecover` v1保存完整图层/素材/几何和PNG缩略图，加载是新文档副本、文件目标为空。原PSD/XCF数据不迁移；XCF母版不会以旧PSD冒充当前模板。图片等比开关控制全部手柄及数值，边柄缩放固定对侧中点；文字排版框语义不变。见[ADR0053](../adr/0053-local-only-cover-templates.md)。下述GIMP选择页是上一候选历史，不是最新产品入口。

2026-09-22 可选 GIMP：`cover_workbench.CoverWorkbench` 现在是无启动副作用的编辑方式入口；仅显式使用才创建原 `cover_gimp_workbench` 和 `GimpSession`。冻结帧、待打开路径由入口持有，直接传入选定编辑器；重连已有会话时仍创建此次传入的新帧文档。`cover_gimp_runtime` 只读版本/资源检测，配置可用、检测未选择、不可用三态分开。精简 toolrc/sessionrc 写入按运行时区分的应用专用目录，字体加载亦沿用此目录；主题使用现有深浅色，完整工具下次启动可恢复。文档身份/保存回执/模板/草稿桥接不变。见 [ADR0052](../adr/0052-optional-gimp-cover-runtime.md)。本轮仅离屏验证宿主，实际原生图形流程待用户检查。以下 9 月 21 日条目是旧候选/日常包历史。

2026-09-21 当前源码/可用候选 bdb2560：默认 `CoverWorkbench` 指向 `cover_gimp_workbench`，由 `GimpSession` 启动应用专用 GIMP 3.2.6 独立单窗口。冻结帧经本地会话暂存，GLib 主线程插件按会话/文档/请求 ID 串行处理；宿主管理目标能力、原子发布和活文档一致性后才标记保存。原生 Ctrl+S/另存回执同步宿主，工作台关闭不强关 GIMP。标题框按文档保留未应用输入，空闲时同步原生文字。模板母本改为自包含 XCF + PNG + 稳定槽位 parasite，旧 PSD/元数据/收藏/草稿备份保留，每文档独立双代 XCF 恢复。PSD 为带明确栅格化提示的交换格式。详见 [ADR0051](../adr/0051-local-gimp-cover-document-ownership.md) 和 [使用说明](../integrations/GIMP_COVER.md)。

用户已要求停止进一步验收并写文档；实际日常包仍888d610，候选未提升。R7 Studio 取帧/播放通过，短片预检因隔离工程媒体尾点不一致失败，未重跑；不以新封面接通证明全部字幕导出已验收。以下 Photopea 架构仅描述旧日常包。

2026-09-21 封面第二轮：默认入口改为 `CoverWorkbench` / `PhotopeaPane`，官方在线 iframe + 独立 Qt WebEngine profile。外层仅模板、当前帧、PSD、图片导出和快捷标题；字体/PSD/图片以客户端消息桥传入，宿主管理目标与原子落盘。命令 ID/token、文档 source、二进制回传和本地写入共同决定保存完成，加载/故障不自动刷新。`CoverLibrary` 自包含 PSD 模板用稳定 layer ID 槽位，版本资源先写后切元数据，草稿独立双代恢复。见 [ADR0050](../adr/0050-photopea-cover-psd-and-template-ownership.md)。

已在日常888d610交付。原生变换尚未确认时，排队脚本不冻结输入，收到关联begin才禁用编辑，避免用户无法Enter/Esc；多图拖入按放置/图层刷新完成串行继续。窗口变化防抖调整浏览器缩放与官方fitTheArea，并清除旧文字光标造成的浏览器横向滚动，不删改官方DOM/广告/品牌。PSD真实可编辑性与字体替代分别验收；Photopea加载本地字体无需系统安装，外部Photoshop仍需自己的字体。

`CoverEditor` 保留旧 `.2bytecover` 和离线编辑；新底图解锁，旧锁状态不变。八柄以 10 DIP 显示/20 DIP 命中，最近柄优先，角点比例与边柄单轴语义在按下时冻结，一次拖动一次撤销。固定画布只在输出裁切。局部属性、缩略图/锁/显隐和列表拖排替代宽表单。`cover_psd` 用随包 ag-psd 写真实文字/独立像素图层及受支持效果；仅内嵌快照指纹未改变的 PSD 可还原 Qt，外部高级 PSD 留在 Photopea 编辑，不悄悄栅格化。

2026-09-21 主题事件与材质节奏：MotionSpec breathe轨可选 `durationMs`（120..30000），Python ownership和JS调度使用相同微秒边界，暂停子时间线保持真实周期速度，父时钟只seek当前cue容纳的前缀；旧轨不变。见[ADR0049](../adr/0049-real-time-material-cadence.md)。固定非发光木纹/刻槽不强制持续循环；自发光CRT保留扫描。定向动画修订装载当前打包技能并允许相关HTML/MotionSpec变化，使用既有单候选输出预算；当前稿安全/显式CONCEPT承诺仍检查，旧“四对象+无限CSS”不套入GSAP修订。严格仅材质修订继续冻结结构与动作。图审少量帧不能认定连续无闪烁，需同条件连续字区和实际EXE成片。

2026-09-21 本地封面：`cover_studio` 在按钮点击时冻结工程域快照/视频图/毫秒位置，并复用 `frame_export` 全画幅合成；`CoverEditor` 为独立模态窗口，不使用 Studio 撤销栈。`cover_document` 自包含 ZIP v1 保存原图与结构化文字，`cover_canvas` 用像素坐标和 QGraphicsView 交互，`cover_render` 为画布/原尺寸 PNG/JPEG 共用文字栅格和图片语义。文件任务读取快照与 QImage，期间禁用编辑控件但继续处理 UI 事件；不启动识别/设计模型。保存工程、导出图片、保存帧三套路径偏好独立。见 [ADR0048](../adr/0048-portable-cover-documents.md)。

HTML 装饰边界：`theme_visual_bounds` 通过时间轴「调整 › 更多」的测量菜单显式离线测量，按当前帧率遍历重叠主题完整时段，保留绝对工程时间，联合透明像素外接范围；640宽测量图加2测量像素保护边界。结果按文字/样式/变换/起止/分辨率/帧率指纹存在既有 `studio_state` 扩展区，应用可撤销；失效时明确提示文字框回退和手动固定位置。上限24个主题、每条15秒，不在播放热路径渲染。完整取帧始终合成全舞台，不依赖选择框；该机制不保证任意外部脚本/非确定动画。

2026-09-21 框体主题重开：`MpvCanvas.load(start_seconds=...)` 必须在发送原子 load-at 前初始化暂停时钟到恢复目标，之后不能再次 force_position(0)。否则初始媒体图绑定会追加 seek=0，保存的 UI 播头仍在主题 cue 内，LIVE 持续出界并令 StudioReadiness 超时。就绪门继续等待实际字幕结果，不以镜像出现代替 LIVE 成功。实证与回归见主题框体恢复计划。

2026-09-20 本轮：`project_range`/`ProjectRangeBar` 统一工程 In/Out；`segment_lineage` 保留切割实例关联；导出/队列持有独立工程域快照与ASS，不依赖预览文件生命周期。`speaker_organization` 将统一/背景轨与身份原证据分开，批量操作为单条撤销命令；非MOSS新任务默认统一轨。旧 `project_stack_layout` 运行期偏移于2026-10-05改为读取已保存布局警告，实际分配只发生在初始生成或显式重新排版；`frame_export` 冻结时间与媒体图后独立解码合成，输出原画布尺寸。其余边界见 [ADR0047](../adr/0047-editorial-speakers-range-and-frame-snapshots.md)。

2026-09-20 字幕层：source 域 `render.cues` 仅用于 native ASS，LIVE cache 使用 `render.timeline_cues`，已投影数据不重建带原始映射的 runtime。单 cue 错误返回临时基础 snapshot，作者主题不变；Scene 后台任务有异常边界和有限重试，坏 cue 不使唯一前景线程退出。阴影使用一次 alpha 的模糊 glyph mask，与生产 CSS 阴影相同语义。压制运行页保留2fps处理帧邮箱，只在展示端按当前逻辑视口等比绘制；日志默认展开、可调双栏、帧状态独立短行，重试清空旧帧。

2026-09-20 导出边界：`export_timeline` 从公共工程域投影构建独立字幕快照，源域预览 ASS 不可进入成片。`export_filtergraph` 对默认几何且不重叠的片段一次解码/滤镜/最终编码，复用音频图；不适配的图保留 `video_export` 光栅合成。`export_progress` 统一工作量总进度，`export_preview` 复用真实合成/编码缩略帧与最新帧邮箱；文件完整校验发布后才到 100%。`export_preferences` 精确迁移旧占位后缀，QSettings `render/preferences_v1` 仅在确认导出/入队后保存策略和前后缀，单次文件名不保存，工程 `render_settings.export_preferences` 可覆盖。见 [ADR0044](../adr/0044-export-timeline-snapshot-and-direct-filtergraph.md)。

## 2026-09-18 II · 8x 播放回归修复

**速度迁移（P0 根因）**：`switch_media_at_async`/`load()` 换绑后显式 `post_set_speed(self._playback_rate)`——mpv 控制器跨工程 reload 存活且 loadfile 不重置 speed，识别前 2x 残留对上重载后 1x 传输层就是"UI 1x 画面 N x"+追随器纠偏风暴（日志实测 2.0→163x 失控）。**时间域属性化**：canvas `_playback_time_domain`（source|content），`_preview_media_path` 绑定与 `_maybe_apply_av_sync_map` 双点设置；proxy=content 恒等（绝不二次过洞映射=§5 双映射防线），original/optimized=source 过 AVSyncMap。**[SeekTrace]**：程序 seek 记 reason/project_target/mapped_media_target/source/time_domain/duration/clamped/blocked；NaN/None 输入（**Python `max(0.0,nan)=0.0` 陷阱，先于钳位检查**）与非零目标的负映射→阻断+暂停+记录，绝不 seek(0)；超时长钳到 duration。**[PlaybackClockDebug]**：PlaybackPerf 10s 窗口读 mpv 实际 speed，与 UI 传输速率差>0.06 即点名。

**代理 time_base 规范化 + 采用门**：optimized MP4 流 time_base 任意（1/16000、1/44100），PyAV 模板 mux 对非 1/1000 输入的时间戳改写会塌缩（12s→2.4s）——`build_continuous_proxy` 先 ffmpeg `-c copy` 规范化 1/1000 MKV（`_normalize_to_millisecond_mkv`，已 1/1000 则跳过）再包级折叠+显式钉输出 tb；`validate_continuous_proxy` ffprobe 时长门（容差 2s）在**构建完成**与**adoption**（旧产物无 v2 标记时一次性验证）双点执行，失衡即删+回退 optimized+AVSyncMap（`continuous.json` generator_version=2/expected_duration_ms）。MKV 输入路径不变（真机 18.4GB 代理验证 14508999ms 通过）。
## 2026-09-18 III · 工程库懒加载 / 播头连续跟随 / 缩略图恢复点 / AI 断句

**工程库懒加载**：`_rebuild_project_library` 改分批创建（`_LIBRARY_BUILD_BATCH=8`，QTimer(0) 链，`_library_build_generation` 失效旧批次——重建/筛选/切管理态即作废）；封面解码移后台线程（worker 出**目标尺寸 QImage**，`library_cover_ready_signal` 回 GUI `QPixmap.fromImage`，label 注册表按 (path,w,h) 派发，占位先行）；滚动位置跨重建保持；`_library_record_is_empty` 要求 `_summary_loaded`（enrich 成功才置位，解析失败回退记录不得判空=批量删除护栏）。compact 列表仍全量参与搜索/排序（records 级过滤与卡片创建解耦）。

**播放头跟随两层**：`reveal_playhead`（85% 阈值/30% 落位翻页）保留给暂停/seek；播放态走 `follow_playing_playhead`——视口锚定播头 35% 连续微滚（漂移 <0.4% 视口不重绘，scrub/pan 抓取不抢回）。"6 秒一跳"的判定方法：先实测 `_apply_project_playhead` 调用间隔（18Hz 健康）再区分视口策略——播头链（position_changed→16ms flush timer→apply）勿动。

**缩略图使能恢复点**：打开流程 `thumbnail_requests_enabled=False`（首绘防 ffmpeg 风暴）后必须恢复——open 收尾 single-shot 恢复+update；`toggle_filmstrip` 重新勾选亦恢复。缺失该恢复点=整个会话 0 缩略图请求（无报错、无事件，只能靠 trace 断点发现）。

**AI 断句/句内节奏**：`sentence_refine.py`——LLM 只返回**原文字符索引**（`split_after_chars[i]`=第 i 字符后切分，边界 i+1；尾字符后禁止）；字符守恒由构造保证；护栏=每段≥3 字（白名单语气词独立单句豁免）+space 必须紧跟白名单语气字+越界/尾界拒绝；时间分配 `_word_evidence_for_cue`（工程 asr_evidence 词级）优先，占比兜底且 `estimated_timing` 显式标记并写 studio_state 提示。应用侧 `studio_sentence_refine_ui.py`：QThread worker→`_apply_sentence_refine` 按**索引降序**下推 SpliceCuesCommand（先 splice 会移位后续索引）包撤销宏；幂等=`studio_state.ai_sentence_refine.processed_cue_ids`；入口=时间轴工具栏"AI 断句"（选中范围=字幕表多选∪时间线选段∪当前选中）。2026-10-15 起入口在建线程前先查 `llm_config.text_ai_key_missing(settings, "group")`，没 Key 时只弹 `app/api_key_explainer.offer_api_key_help` 的说明框，不建线程、不记失败范围；AI 词库校对页「AI 校对」（`GlossaryProofreadPage._run_ai`，查 `"polish"`，教学离线替身时跳过）同理。同晚其余入口改用 `api_key_explainer.ask_for_key_if_missing(widget, settings, stage, status=…)`：AI 设计 `StudioAIFlowMixin._ai_needs_key`（生成 / 微调 / 特效调整，查 `GLOBAL_PROVIDER_REGISTRY.settings()`）、查找替换 `_do_ai_preview` / `_do_terms_ai_preview`、`SubtitleTranslationDialog._start`（只缺 Key 时「开始翻译」不变灰）、术语库 `TermLibraryDialog._ai_update_needs_key` 与 `BatchUpdateDialog._start`；剪辑助手 `rank_candidates_with_llm` 没传 `post` 且缺 Key 时直接抛“没填 API Key”，由 `analyze_highlights` 落到本地候选。

## 2026-09-18 II · 进入路径分片 QC / recovery 指纹边车 / 换绑采纳挂起 seek / 诊断修正

**进入路径（QC 分片）**：全量 QC 扫描改为 `_start_chunked_qc_scan`——`SubtitleQCEngine.build_context/evaluate_cues`（analyze 复用同实现，逐 cue 结果与同步版逐一致），400 cue/片经单发 QTimer 链在 GUI 线程分批执行；`_qc_scan_token` 失效保证编辑/切工程时旧扫描作废重扫（编辑期小改仍走 analyze_incremental 增量路径，不变）；完成时统一落 `_qc_result/_review_risks_cache/_safe_fix_plan` 并按需刷新 priority/critical 过滤。`_refresh_review_risks(sync=True)` 供测试/同步调用方。动机：同步全扫在首帧前阻塞 1322ms，mpv 已 loadfile 但首帧确认走 GUI 线程 IPC。QC 纯函数（`normalize_candidate_text`/`segmentation_equivalent`）加有界 lru_cache——同一文本对在等价判定/votes/冲突分类被重复求值，真实工程全扫 672→334ms。

**recovery 指纹边车**：`save_autosave`/`save_autosave_revision` 写主文件同时落 `<stem>.fingerprint.json`（`_content_fingerprint_payload` 与 `project_content_fingerprint` 同一规范化，含 project_id）；`recoverable_autosave(official=已载对象)` 免官方二次解析；`autosave_fingerprint_sidecar` 校验 mtime 新鲜性，`_resolve_project_recovery` 命中"边车指纹==官方指纹"直接判定 official_unchanged_fast（免 9MB 候选解析，重复进入 438-710→12-114ms）。旧 autosave 无边车回退原路径，格式不变。

**换绑采纳挂起 seek（修首跳吞 seek）**：`_activate_multitrack_preview` 换绑分支在 `exact_seek_pending` 时用 `_active_seek_trace["target_seconds"]`（挂起精确 seek 目标）替换可能过期的 `timeline_ms`（跟随定时器未传播），并重映射 source_ms——否则冷缓存首次会话的 original→proxy 换绑链会把用户首个跳转吞回恢复播放头。勿用 `visual_position()`：画布未绑媒时它是 0。

**PlaybackPerf v2 + 心跳降采样**：mpv 属性以捆绑 v0.41 IPC 实测为准——有效 `decoder-frame-drop-count`/`frame-drop-count`/`vo-delayed-frame-count`/`estimated-vf-fps`（已入 OBSERVED_PROPERTIES），`drop-frame-count`/`vo-drop-frame-count` 不存在（旧代码恒 None 根因），`mistimed-frame-count` 情境性 unavailable→记 "N/A" 不默认 0；窗口报累计计数**增量**（当前值<上窗值=换源归零，按当前值重算）。MEDIA_CLOCK_POSITION/OWNER 心跳快照 1Hz 采样落盘，暂停/倍速/属主/媒体源变化立即落盘，非 heartbeat 来源（seek/observe/mutation）全量——暂停挂机不再刷数百 MB 日志。GUI 停顿测量方法论：dispatcher awake→aboutToBlock 忙段（awake 间隔含空闲，会高估）；呈现帧率以 estimated-vf-fps 为准（QTimer/paintEvent/标称 FPS 均不替代）。

**工程库批量管理**：`StudioHubMixin` 选择模式（`_set_library_manage_mode`，卡片/列表行 QToolButton checkable 化、路径键控勾选集合、管理栏=计数+选中空工程+全选+删除+完成、Esc 快捷退出）；空工程判据=cue_count==0 且无可用源媒体；删除语义同单卡右键（unlink .2byteproj+批量清 recent_projects），`[LibraryBatchDelete]` trace。

## 2026-09-18 · 预设渲染兜底 / continuous proxy / 剪辑助手

**预设字幕消失（P0）**：`_ass_preview_revision` 不再按 remotion 路由剔除 cue——advanced cue 常驻 live ASS 轨作 LIVE 近似；`ensure_active_subtitle_renderer` 在 advanced 无帧（迟到/失败）时所有权回退 NATIVE，帧就绪后按既有 overlay-先撤/native-后恢复换轨（无双渲染）。不变量：应用样式前后 cue 数/model/timeline/ASS 事件数不变（test_preset_subtitle_survival）。[SubtitlePreset] 在两个 push 点记录 preset/scope/cue_count/route 计数。

**continuous playback proxy（P0 播放）**：`avsync.build_continuous_proxy`——PyAV `add_stream_from_template` 包级 remux，把音频钟定义的联合洞从后续包 pts/dts 折叠（每流独立洞表：洞边界两流相差 1~2 帧；洞内散包钳洞起点；流内 dts 单调保护；EOF flush 包跳过；**勿设 packet.time_base**，av17 会 EINVAL）。验证口径：包数逐流一致、时长=跨度−洞、复扫无洞、跨洞窗口可解码。`IndexedMediaCache.playback_source` 驱动 remux→扫描→代理全链并返回 (path, kind)；`_preview_media_path` 代理就绪即换绑（[StudioPlaybackSource]，reason=proxy_ready/near_gap_boundary/paused/exact_seek）；代理绑定时 `_maybe_apply_av_sync_map` 把洞折叠为恒等（保留手动校正，时长用内容时长）；filmstrip 同走 playback_source。canvas [PlaybackPerf] 每 10s 报 seek_requests_10s + mpv drop/vo/mistimed（set_paused 启停）。gap 冻结策略退位：连续播放不再按原始洞长停摆——代理时间轴即内容轴。

**剪辑助手（P1）**：`SmoothCardList` 接管 wheelEvent（notch→110px；pixelDelta 触控板直通）——ScrollPerPixel 的 singleStep 会被 Qt 派生成 sizeHintForRow（整卡高），一格=3×320px=960px 是跳卡根因。分析链五字段：prompt 明确"event_summary 是事件概括、复述字幕=失败；clip_reason 是编辑判断、列数据=失败；敢于写保留意见"；schema 加 event_summary(10-160)/clip_reason(12-240)/context_required(low|medium|high) 必填；parse 映射+旧字段回退。卡片层级：hook(highlightTitle)→"为什么值得剪"(surface 底+accent 左缘)→"发生了什么"(透明底+细边)→单行"观众反应 弹幕N·峰值X×·惊叹·笑声"+上下文→2×2 动作（<520px）；原始弹幕/引用默认进详情；正文钳 2~4 行。数据类 HighlightCandidate 加可选 event_summary/clip_reason/context_required（旧工程兼容）。
## 2026-09-17 II · 长FLV音画同步 / 识别交接刷新 / 模型列表会话稳定

**AV sync map（P1）**：真实 4h 直播 FLV 诊断定案——**14 处 A/V 同位同时长 timestamp gap**（直播断流，录制器两路时间戳一起前跳；累计 45.2s，首洞 5902.5s=1:38:22）。时间戳本身健康（PTS 偏移全程恒定、两路内容时长互匹配），错位来自**按时间戳寻址（mpv，master 时钟）与连续解码（ASR 提取、音频引擎 `-ss+atrim=duration` 窗口）两种消费方式的分歧**——每过一个洞差一个洞长，字幕落在内容域、mpv 在时间戳域。`-copyts` 把 gap 原样带进优化副本（实证），**不需要调整**。方案：工程时间轴=**音频内容域**（字幕/波形/音频 PCM 天然一致，零改动），`twobyteasr/playback/avsync.py` 的 `AVSyncMap`（洞→分段线性映射，音频侧洞定义内容钟）在两个单点翻译：①`studio_video_canvas` 观测漏斗 `_source_position_to_project_ms`（mpv 时间戳→内容 ms，洞处时钟自然停走=视频冻结+音频静音，诚实呈现断流）与 seek/loadfile 的 mpv 目标（内容→时间戳，`seek(seconds=…, project_ms=…)` 双参管线本就支持）；②音频引擎命令构建器的 `-ss`（`av_sync_map` 随 synchronize payload 过管道到隔离音频进程，序列化 dict）。洞检测 `scan_timestamp_gaps`：ffprobe packet 流（不解码）在**优化副本**上单次顺序读（18GB 实测 **14.6s**），缓存 `sync-map.json` 于优化副本旁，`[AVSyncCheck]`/`AVSyncMap` 进 studio trace；健康 FLV=恒等映射零行为差异。手动分段校正：主轨头右键"音画同步校正…"（播放头起偏移 ms，0=清除），存 `studio_state.av_sync_overrides` 叠加在自动 map 上。已验证 map 落入用户缓存（14 洞/45,244ms）。

**识别交接刷新（P2）**：真机日志定案——handoff 的 reload 走 `StudioReadiness` gate，**fail（30s 超时）/cancel 完全无 trace 无通知**，Studio 静默保留 0 字幕旧工程（用户只能回工程库重开）；且 `edited_during_run` 用 autosave 代次判定，无编辑的周期保存也会顶掉代次误弹"保留编辑"框。修复：`STUDIO_OPEN_FAILED/CANCELLED` trace + 芯片提示 + `_pending_recognition_reload` 挂起（成功 OPEN_FINISHED 清除；下次进 Studio 自动重试 `_retry_pending_recognition_reload`）；编辑判定改 **undo 栈计数**（0 字幕工程免弹框）；交接重载经 on_ready **保留 playhead/zoom/scroll/selection**；`[StudioSubtitleRefresh]`（asr_completed/segments/project_model_updated/timeline_updated/subtitle_list_updated）。数据链本身（reload→hydrate→cue_model）一直正确——坏的是可达性。

**模型列表（P3）**：`FramelessPopupCombo.selectedFirst` 从"每次打开把选中项搬到第 0 行"改为**每 widget 生命周期一次**（首次打开置顶）——会话内点击模型/配置不再跳行，最近使用在下次构建（重开/重启）随选中恢复置顶；last_used 经既有保存事务（开始识别/保存按钮 `save_runtime_settings`）持久化；`[ASRModelOrder]` trace。round40 断言同步更新。

**回归边界**：叠加轨（V2+）与导出链的 seek/烧录仍按时间戳域（gappy 媒体上建议只用主轨，见 KNOWN_ISSUES）；音频窗口跨洞时洞内欠载=静音（断流事实，非 bug）。`tests/test_avsync_subtitle_refresh_model_order.py` 10 项 + round40 更新版 + 上一轮 FLV 套件全绿（163 相关回归过，1 失败=KI-35 既有）。


## 2026-09-17 FLV 优化副本与渐进波形

`indexed_media.py`（`GLOBAL_INDEXED_MEDIA`）从"FLV→MKV seek 索引"升级为**无损优化副本**服务：FLV 先按 codec 门控（video∈{h264,hevc,av1} 且 audio∈{aac,mp3,ac3,eac3,flac,alac}）尝试 **MP4** remux（`-copyts -start_at_zero -c copy -avoid_negative_ts disabled -movflags +faststart`，MKV fallback 用 `-f matroska`），失败或校验不通过自动降级 MKV，仍失败回退原文件并记录；`-progress pipe:1` 提供百分比、可取消、页面关闭时 `cancel_all()`；v2 缓存键 `optimize-v2|path|size|mtime`，旧 `seek-v1` MKV 缓存继续直接复用。**原始 FLV 永不被修改**，消费方（mpv 主轨预览、叠加/音频层、时间线 filmstrip 缩略图）一律经 `resolve()` 非阻塞换绑。

波形管线（`waveform_cache.py`）改为四段渐进发布，cache key 仍按**原始文件**身份（remux 无损，容器换代不使波形失效）：① coarse 头部（原文件顺序解码前 120s@2kHz）秒级出现；② FLV 等 remux 完成后由 `generate_outline_from_media` 在**优化副本**上以单进程多输入 `-ss` 采样整段轮廓 outline 级（FLV 上绝不随机 seek）；③ 全量 16kHz 解码从优化副本顺序读取，`_LivePyramid` 边解码边把 lod0 bucket 追加式归约进各层 LOD 文件，每个发布 tick 原子写 `metadata.json`（coverage_end_ms/各层 frames/`incomplete:true`）并向前台提交快照——**不做 staging→rename**（Windows 下读者持有 memmap 时目录 rename 会失败），读者只读 metadata 声明范围内数据；④ 完成后 `incomplete` 移除。中断后重开在优化副本上 `-ss coverage_end` **续算**（各层未归约尾行从盘上重建，无空洞），结果与一次全量解码逐位一致。

`WaveformCache.choose_level` 在分辨率适配外增加**覆盖判断**：加载中细层级够不到窗口时回退到能覆盖的粗层级（典型为 outline），完整缓存行为不变；zoom 永远是对已有 mmap 数据重采样（envelope 缓存键含视口像素宽），不触发音频解码。时间线音频泳道在 LOADING 态绘制进度文案（"正在优化媒体 x%…/正在生成音频波形… x%"，`waveform_progress_signal` 从 worker 线程回传）。诊断走 `GLOBAL_STUDIO_TRACE`：`MEDIA_OPTIMIZE`（cache_hit/remux_time/fallback）、`WAVEFORM`（coarse/outline/first_partial/full_complete 各段耗时）、`WaveformLOD`（层级切换与 render_ms）。

验收：`scripts/verify_flv_optimized_media.py`（32min 合成 FLV：remux 1.0s/498MB/s stream copy、包级 packet 数一致、二次打开 0ms 命中、PyAV seek 38ms→1ms、波形 coarse 146ms/全量 1.5s/暖开 1ms、五档 zoom 0.01-14ms、取消后无残留 ffmpeg）与 `scripts/verify_flv_waveform_timeline.py`（offscreen 真绘制：partial 20% 时 zoom 重绘 11.5ms、LOD 0↔6 切换、LOADING 文案像素可见）；单测 `tests/test_flv_optimized_media.py` 12 项（含页面级端到端）。

## 2026-09-18 VIII · 波形 dBFS 标尺 / choose_level 覆盖钳制 / filmstrip 身份对齐 / 可变轨高

**波形纵向标尺**：`studio_timeline.waveform_db_heights` 把桶 min/max 振幅经**固定 dBFS 曲线**（下限 `WAVEFORM_FLOOR_DB=48dB`）映射到 [0,1]——同一振幅在任何缩放下同一视觉强度，数字静音平线、-20dB 弱语音清晰。**禁止再引入 per-view 增益**（旧 `gain=0.72/可见窗口峰值` 的逐视图 AGC 使同一声音跨缩放松弱漂移 5.5 倍，是"缩小像静音"根因之一）。部分覆盖前缀按 `_level.milliseconds_per_frame` 时间定位，不拉伸铺满 clip 宽。

**choose_level 覆盖语义（分相）**：请求终点可能携带**容器**时长而音频流早结束（FLV 常态，实测 5381536 vs 5386572ms）。**完整缓存**：终点钳到音频实际覆盖（finest 层 frames×ms+1 桶）且 covers() 用整桶 slack（尾数舍入）——否则整段视图永久跌回 outline 稀疏级（平线）；**未完成缓存**：保持原始请求+50ms 紧 slack，真不覆盖仍回退 outline 剪影（设计行为，`test_flv_optimized_media.py::test_partial_cache_zoom_reads_respond_via_outline` 锁定）。

**filmstrip 身份对齐（铁律）**：缓存 key/身份**一律基于 canonical 原始路径**（paint 侧查询口径，`paint_video_track`/`paint_project_video_track` 都用原始路径）；FLV 的无损优化副本解析在**解码 worker 内部**完成（`FilmstripCache._decode_source`：optimized 未就绪→1s 退避重试不计失败；remux FAILED→退回原始文件）。**不要把 collect/paint 任一侧路由到 optimized/proxy 身份**——两侧身份不相等时解码结果永远画不上（III 轮"送达≠显示"的教训）；continuous proxy 是内容域时基，对容器时间寻址的缩略图语义错误，且其重建会使整批 tile 换 key。解码失败走有限退避重试（`MAX_FAILED_ATTEMPTS=3`×2s，成功清零、离视口重置预算），空投递计失败不进 completed；`FilmstripDecode` trace 可诊断。

**可变轨高**：视频/音频/字幕三类轨高独立可调（右侧 `TrackHeightRail` 30px 常驻 + 泳道分界线拖动双入口），状态在 `_track_height_overrides`、持久化于 `studio_state["timeline_track_heights"]`。**全部几何计算必须走 getter**（`_video_track_height()/_audio_track_height()/_speaker_track_height()`），不要再用 `track_count × 常量` 乘法假设；未设 override 时默认逐像素不变（58/36/说话人量化档）。视频轨头徽章/名称按轨高居中（58px 下与旧硬编码一致），<52px 隐藏名称行；字幕区自带滚动，轨高不撑大 widget 最小高。新增右侧控件须同步让 `_content_right()`/滚动条让位并接 `TimelinePalette` 主题。

2026-09-16 source-8最终包验收：生产0108cca的两个普通短输入分别发出全新333/361秒请求，实际加载2byteskill/审美skill/对应主题参考哈希；三个候选均技术可渲染但审美拒绝。最后初音A从“重做这个方向”结构重做160.766秒，内容hash91b6f462c87e075bc5926e4f53ff9a8b1276588a848693d88e0e1b7314c52aca，经过助手实际全画幅/细节/完整动画自检；正常应用保存49门、新进程重开导出7门通过。额外真实动态视频片段六秒180帧导出通过。用户审美未确认；普通短输入稳定性仍未通过。包内1127条原任务恢复闭环已通过，覆盖下方“最终EXE仍需验证”的过程描述。

2026-09-16本轮源码：source-8由design_guidance加载打包的2byteskill、subtitle-theme-aesthetics及匹配的主题参考，正常生成与完整重做都记录版本、SHA和实际prompt。不再发送强制盒体示例。主题理解、构图、动作和实际渲染反馈进入普通候选/重做路径；三稿合法不等于审美通过。默认显式长等待30分钟，可选15/60分钟，子修复共享剩余预算，Responses与Chat均传递总deadline和独立读取时限。CLI服务schema投影保留本地完整安全检查；同内容JSON不同格式不再被误判冲突final。详见ADR0042。原任务1127条字幕的源码恢复、编辑播放、保存新进程重开已验证，最终EXE仍需本轮验证。

2026-09-16当前：source-7以精简结构示例和空间/时序量化指导将认可作品的通用设计方法接入普通生成和完整重做，共享立体材质/正文载体/因果动作指导，不返回固定模板。完整DeepSeek视觉创作显式启用推理，精确修复/其他业务保持原策略；不修改默认Provider或配置文件；DeepSeek三稿completion预留48000（单稿重做32000），有效等待为配置2倍、最多900秒，显式请求deadline仍保持绝对时限，界面与ledger显示实际值。CSS资源只额外接受有界静态SVG纹理data URL，全部URL逐一校验并阻断转义绕过；data-block为有长度约束的单一声明属性，其他任意属性仍拒绝。档案导入入口独立于草稿显隐；卡片区分动画技术就绪与视觉待检查。见ADR0041。认可原作在最终a1d274e包正常导入/应用保存/重开/导出通过；三轮完整新输出无视觉达标方案（source-6两轮、source-7最终包一轮），生成稳定性目标未完成。不得以保留原作可用或一次技术通过代替该结论。

2026-09-16 Minecraft 轮进行中：MotionSpec 的 Python 预检与共享浏览器 runtime 统一整数微秒、实际节点和属性的半开窗口，顺序相位合法，别名重叠精确诊断；repeat/yoyo 只细分原窗口。预检在 GSAP context 创建前，失败/重挂载清理实例。有限缓动增加固定back.out(1.7)，不接受任意表达式。参见 ADR0039；这项运行修复不代表 Minecraft 视觉验收通过。上轮 CRT 审美结论已被用户否定。

交互式Responses请求走同一付费请求的SSE或其JSON响应，不静默重发；完成事件与逐段正文必须一致，截断/失败保留request_id及已知usage，取消关闭连接。JSON模式完整契约仍本地校验。CLI无头工具被拒且无输出时立即失败，不扩权。协议依据[OpenAI Responses](https://developers.openai.com/api/reference/typescript/resources/beta/subresources/responses/methods/create)。

当前创作入口为source-5：只带相关历史，6秒作品先于短cue适配，不固定长条/底部构图。方向预览生成全部144帧/24fps MP4与完整画幅GIF播放窗口；静态卡片明确标为细节放大。每个候选可完整重做（generation调用）或局部微调（repair调用）。完整重做保留真实单候选原响应及带哈希的同伴集合，恢复时显式合并并核验，不把合并数据伪称模型原文。选择后仍复用作者源码，重新创建运行实例并做短长句/实际像素校验。agy原生schema使用RE2兼容投影，完整原schema及安全规则保留在本地校验。

2026-09-16 AI质量轮（r5闭环验收通过）：作者契约版本source-4取消标签树多样性技术门和逐轨首帧opacity门。MaterialContract按实际class节点及作用样式核验，缺失材质层可与数值错误合并一次严格局部事务，结构修复只能改诊断指定路径。子调用持久化实际输入/schema、原始响应与重建结果。共享GSAP对50–100ms cue使用稳定阅读姿态并在原cue尾清场；真实浏览器通过隐藏语义正文前后像素贡献检测父opacity/clip/mask，审美仍由本人读图。历史Balatro反馈只用于对应题材，详见ADR0038。

合法候选独立保留并立即开放实际预览/用户选择，失败卡片明确路径并禁用采用；局部技术重试与视觉反馈沿用原Provider/模型、冻结身份及其他候选。视觉反馈限CSS布局/材质和MotionSpec，字形/颜色保持。选择后的完整动画验证继续严格，失败同伴摘要不能阻断有效稿应用。用户点击采用记录本人选择，不伪造外部评分，也不要求外部审核服务。Responses设计请求使用JSON模式与input_text/input_image，交付继续本地完整schema检查；取消/父时限丢弃迟到结果，设计链不再隐式探测或自动重发付费请求。共享排版按祖先content width扣除padding/border并保留不足1px舍入容差，正文与装饰副本使用同一边界；诊断包含caption_layout。源码旧响应恢复与最终r5真实新生成分别完成应用、主题/工程保存、新进程重开、3秒实际导出；恢复不冒充新生成。最终请求f1ce7ee7f2b84707a15e76f834970d2b采用CRT稿，技术通过不保证视觉质量。详见2026-09-16-ai-design-quality归档。

## 2026-09-16 r3 用户反馈修正

`studio_track_header`统一字幕/V/A的24px三列按钮、4px间距与8px右留白，列中心152/180/208。V仅画面/锁/删除，A仅声音/Solo/删除；音量操作只保留实际音频目标，既有AVTrackGroup去重混音。关联片段删除由DeleteTrackCommand快照原子完成，只清理涉及的空组；校验/保存不再压平时间空隙，显式波纹另行执行。见ADR0037。

离线片段菜单、离线通知与素材池共用按asset ID捕获的文件选择及后台验证；不存在原目录退回有效用户目录。短源/缺音轨明确确认，解码失败可见，取消不改工程。MediaGraphCommand按稳定ID重绑sequence；MEDIA_POOL变化重新调度波形并拒绝旧源缓存，覆盖重链/撤销/重做。

新生成先分配UUID并显示准备/取消，再检查选中cue、正文、Provider等；无效状态解释下一步，异常恢复按钮。UUID传入原Draft/Provider链路，保留流式解析、预算及取消清理。窄窗口的输出区域也立即显示阶段和请求ID。最终eff720b包真实请求40930336a41d469db7a8b5cbf0d917c7返回三稿15预览，但Astra全部拒绝；未应用保存主题，不能沿用r2恢复草稿成功结论宣称新AI全闭环通过。

主轨删除后晋升其他已有视频片段时，兼容VideoSegment保留其源/时间跨度比例；双向映射、导出源区间和切分均使用该比例。只有旧数据缺失timeline_duration时才补源时长，不新增schema字段，不把2倍速片段恢复为1倍。短替代源即使仅少20ms也明确提示，避免容差掩盖编辑范围损失。

主视频的 sequence 绘制与副轨媒体图绘制分别消费同一后台探测结果；主轨按 segment 的实际源路径显示“媒体脱机”，密集视图保留警示色，并排除脱机素材的缩略图视图/读取。重链接后恢复标签及缩略图，绘制线程不探测文件系统。

2026-09-16补充：工具栏CC新建空字幕轨，T优先在已选轨头创建字幕，Add/Delete统一事务与正式`ensure_active_subtitle_renderer`刷新；真实页面测试保证命令不抛异常而造成键盘继续传播。关联音频的timeline时长由变速视频决定，不能用源区间长度重置。全视频脱机但音频端点已解码时，音频证明解除准备门。静态集合最多32帧/48MiB、预热最多12边界/1秒；当前准备未改变时不重复提交。临时文本/时序/位置参与场景身份，主题失败按轨道/cue提供原因。

## 2026-09-16 默认混音、Solo与删轨（源码及独立包功能验收通过）

缺省及历史自动follow字段解释为全可用未静音音轨混音，旧明确manual字段仍可在“旧版指定声音（兼容）”中查看/取消，不转换为Solo。音轨头原皇冠位置的S写入既有soloed；独立音轨同样参与，关联V/A按同一身份去重。Solo临时优先于旧manual，Mute优先于Solo。UI、预览与导出继续共同消费audio_graph。

`DeleteTrackCommand`只删工程引用并保留媒体池/磁盘文件，关联V/A作为一组处理，字幕轨同时移除其speaker/cues；撤销恢复轨序、内容、既有状态字段及选择。轨头明确Delete/垃圾桶/右键菜单；文本焦点仍由Qt编辑，片段选择保持片段删除。`MediaGraphCommand`只恢复实际被修改的studio_state键，不回滚后来移动的playhead。媒体图校验仅同步现有链接；未引用纯音频的自动建轨限于导入/旧项目初始化，避免删轨后重生。空轨参与布局，作者轨序保持。

集合渲染在删轨、撤销等新revision出现时主动预备当前窗口；暂停状态不能仅查询旧缓存，否则所有cue会长期pending。正常源码三轨混合及最终包三/四轨增删、焦点Delete、撤销、保存重开、实际导出通过；11组消费PCM验证默认混音、单/多Solo、Mute及失效恢复。证据见9月16日完成计划；精确短边界及严格性能仍未通过。

## 2026-09-16 重叠cue集合前景（功能验收通过，严格边界仍开放）

`CaptionScene` 在重叠cue出现时成为该工程的字幕前景所有者，随后单cue/空窗也由集合处理，单条编辑选择不决定可见集合。每条cue保留作者位置、缩放和时间，依时间轴轨序合成到同一个不可变RGBA，再经mpv一个字幕overlay上传。原生/静态高级由共享Qt光栅和动画图采样；HTML由独立 `WebSceneCache` 的最多3个浏览器租约处理，浏览器等待不阻塞其他静态像素。缓存按字节淘汰（静态64MiB、HTML48MiB），不是轨数上限。

准备失败按cue隔离。上传在GUI和actor两处校验工程对象、mapping/visual revision、seek generation、当前活动集合；旧单cue生产者被入口守卫拒绝，换工程/关闭释放集合状态。trace记录expected_cue_ids、每cue路由/位置/alpha、合成提交。多轨功能、预热及交互证据见9月16日完成计划；短cue连续边界静态1空白帧、HTML1旧字帧及严格性能四门失败继续由KNOWN_ISSUES跟踪。

## 2026-09-16 媒体可用性与无源区间（源码及独立包功能验收通过）

`media_availability` 将文件系统/解码探测放入可终止spawn进程，逐路径超时、取消回收；GUI只消费缓存，以项目对象和完整路径列表拒绝过期结果，刷新既有 `offline/relink_state`，不增项目schema。正常重定位先后台验证，再推入媒体图撤销命令；同asset路径变化同时重绑主媒体与sequence/segment源引用，编辑时序保持。文件变化签名触发重探，正常3秒巡检复用解码身份。

无可用媒体的时间线区间继续使用唯一PlaybackClock；无解码器ACK的定位通过明确的 `begin_unattached_position` 增代并清除等待，MpvCanvas忽略旧mpv观测但保留字幕面。返回可用片段恢复原媒体时钟。纯音频/无视频场景消费与导出相同的resolved音频集合，避免重新指定一个隐式master。导出按范围检查使用素材，缺失时明确要求重新链接，避免静默略过。源码及最终包正常界面已验证全部视频脱机仍有独立音频/字幕/时钟、重新链接保留编辑、撤销重做、运行中失效恢复与缺素材导出拒绝，详见9月16日完成计划。路径权限/网络错误分类由定向测试覆盖，不将本地夹具扩称所有网络设备实测。

## 2026-09-16 AI解析、候选审核与保存重开

`provider_stream` 按增量UTF-8→SSE事件→正文→明确终态分层，推理/工具/进度不混入正文；完整JSON、fenced JSON和明确JSONL分别解析。截断pretty JSON不再误转JSONL，原8912请求准确报2605字符/line61 column19截断；不臆测原始未保留的Provider停止原因。冲突final、取消、非零退出、正文截断分别失败，不新增无提示整段重试。

草稿继续入口校验原ledger大小/hash、Provider/model和cue身份；保留失败原文、有界修复上下文、候选独立ID与完整主题契约。本人审核按候选源hash绑定，失败候选在选择及应用层都禁用（ADR0036）。本轮DeepSeek真实生成后A通过本人15预览/六验证帧检查，B/C保留失败；最终包继续同一真实草稿完成应用、保存主题/工程、新进程重开。

HTML冷启动最初数秒可先显示近似LIVE镜像，完整HTML worker接管后才有全部装饰和准确布局。最终包重开3.3秒截图仅为早期状态；额外进程等待15秒的真实WGC确认完整折纸边框恢复，工程文件SHA不变。此观察不构成冷启动首帧时延达标声明。

2026-09-15历史取证（多cue所有权已由上文集合替代）：`scripts/analyze_caption_boundary.py` 分别报告空白、错误cue集合和每条cue首个实际采样帧。重叠A+B必须同时存在各自独有白字像素，不能凭非空或单cue相似度算通过。同位置原生cue会相互遮挡；高级GUI仍只有一个活动渲染cue，观察线程的多匹配分支交还GUI，完整重叠呈现尚未实现。

`scripts/match_visible_frame_pts.py` 是离线验证入口：已知video viewport及无遮挡ROI，完整解码源文件有理PTS，再匹配WGC画面像素；支持不等间隔PTS，不按标称FPS插值。重复/弱匹配明确不确定，不把最近候选写成已知PTS。该方法独立于应用Clock/内嵌条码，不证明显示器扫描时间，也不代表当前mpv提供了缺失的video-pts属性。无条码CFR正常UI样例131个播放采样匹配、8个不确定；VFR时间戳语义由离线测试覆盖，未宣称任意视频可唯一匹配。

2026-09-15：`PlaybackCaptionCache`的路由只消费原始作者recipe，与GUI前景仲裁一致。快照中的字体/换行测量字段不代表高级能力，不能再次路由并由`CaptionBoundaryPublisher`给普通ASS添加第二份字。24fps双说话人正常窗口与底层overlay命令已验证；该修复不代表多高级cue合成或严格首帧门完成。AI名称补全、数值/技术修复和单候选重做均扣主请求剩余时间，名称补全另存metadata-invocation；正常Grok三稿仍可能在原300秒期限内无有效正文，不能将思考事件认作成功。

2026-09-12续接AI：`provider_input_budget`按五操作检查输入/输出预留/图片与源像素裁剪，broker预检先于健康探测；Grok大输入用已验证官方`.json --prompt-file`协议，完整schema仍走原生参数，临时文件finally删除。`authored_repair`聚合独立错误；本地精确stage归属/元数据转换不丢原字节，模型只patch已列叶节点/CSS值，结构失败只重做单候选并仅给其他稿的DOM签名。最多一次patch及每候选一次再生成，完整diff/契约/父取消守卫及子调用用量记录。新稿正文首帧须可读，旧导入格式保持。60项回归、df50离线预算与两历史安全派生真实DeepSeek修复通过，正常窗口完整闭环尚待验证，见[ADR-0031](../adr/0031-operation-budgets-and-authored-repair.md)。

2026-09-12续接：`CaptionPixelCache`在快照缓存之外预取真实QImage/HTML首帧（独立页租约、待办8、32MiB LRU），按项目/revision/viewport/hash提交，Web有效像素身份参加前景所有权。actor非阻塞排空已到达的媒体事件，visual tick及时消费内存观察而非等待150ms生命周期同步；同Clock重新采样一次边界deadline，去除第二个16ms排队，不延长cue。单一Clock保留全部epoch/seek/pause守卫，观察年龄推进及前向对齐不接受反向跳。源码60fps三路39帧正确，完整矩阵/性能/冻结仍待验证，见[ADR-0030](../adr/0030-caption-pixels-and-timely-observations.md)。

2026-09-12：MotionSpec 有限数值越界增加一次同 Provider 白名单 patch，typed validator error 为允许路径唯一来源；patch 后保留完整作者/HTML/CSS/DOM/身份验证及operation/generation/cancel守卫。新的实际请求持久化有效prompt/hash/schema/client类型，历史没有保存的HTTP正文不回填。

编辑选框由 `selection_geometry` 消费当前实际渲染主体：libass 同字体光栅、高级最终显示光栅、HTML同worker字体ready和布局稳定后的语义主体/局部装饰alpha。暂停选中时事件驱动合并失效，播放/无选择隐藏；光栅viewport→contentRect→DPR单链路，4逻辑像素padding。mpv显式加载随包字体，避免Qt测量Heavy而mpv回退雅黑。详见[ADR-0029](../adr/0029-numeric-patch-and-rendered-selection.md)，验收限制以当前状态为准。

2026-09-12：CLI操作由`RequestOperations`按种类保存独立token/request/generation；最终信号附带request_id，迟到或重复回调不能覆盖当前状态。结构化边界先校验Mapping/JSON/JSONL终态，再构建主题；deadline报timeout，草稿关闭不改写原始失败。

本轮主题输入由`theme_metadata`统一规范化稳定`id`与1–80字符单行`name`：只解开独占WebTheme包装，别名theme_name/display_name/title只在边界迁移。其余内容合法但缺名才允许一次仅元数据repair，仍缺则安全唯一可编辑fallback并记录；错误类型/视觉错误不靠fallback通过。主题库和归档保存前完整验证；库以临时JSON/fsync/replace发布，归档还在发布前重读JSON/HTML。已有合法id保留，缺失才派生，重命名不更换id。DeepSeek chat使用JSON mode，完整Schema由提示与本地验证落实；Responses路径发送结构化Schema。正常播放消费不可变prepared cache，旧无id主题只在后台冷准备时确定性派生身份，不能声称所有旧工程已在load时一次迁移。草稿receive/ready/stage按身份、阶段、取消状态拒收旧回调；concepts_ready允许审核恢复重入，不是全链恰好一次保证。见[ADR-0028](../adr/0028-theme-metadata-input-and-publication.md)。

时间仍由`PlaybackClock`与`ClipTimeMapper`负责。尺标单点释放只发一次exact；实际拖动暂停并按16ms有界合并coarse，释放丢弃中间目标后exact，并保存包括buffered resume在内的原播放意图。seek后350ms内actor观察间隔8ms、GUI同步16ms，以降低已完成帧被75/150ms轮询迟报的问题；只有T5观察到目标帧信息与T6 seeking=false都就绪后才恢复普通间隔，避免ack先到导致额外150ms轮询长尾。本机mpv未返回video-frame-info/pts时保持未知，不能用Clock目标冒充视频帧PTS。Windows Studio可见时持有1ms Python线程交接租约，隐藏/销毁恢复原策略。`TWOBYTEASR_PLAYBACK_PROBE=1`才记录有界内存时序；不在播放线程写文件。源码112边界P95曾低于8ms，最终r6原生2.897ms/HTML8.112ms，HTML未稳定通过8ms门；移动paint最大49.736/66.212ms，详见活动计划，不能宣称用户200ms现象已关闭。

本轮 `ui_flush` 与同一个 Clock 的 visual tick 共用既有 QElapsedTimer elapsed，避免 Windows Python 3.10 monotonic 量化造成重复目标；时间轴先提交目标，独立鼠标透明子控件仅异步更新线与时间标签的新旧小区域，无额外计时器或同步 repaint。播放期间保留 refcount/gen0/gen1，只推迟自动 gen2；每秒检查私有内存相对增长，128MiB触发恢复，不是内存硬上限，暂停/隐藏/关闭也恢复，显式collect不被禁止。静态高级字幕仅在无tracks且无effect_layers时跳过重复分层光栅，带隐式后处理或动画的路径保留。三DPR与旧可见settled图最大通道差≤2/255，非字节相等；实际首遍Qt光栅仍有约199ms长尾，严格播放门未通过，不能将修掉重复工作描述为全部卡顿根因关闭。

HTML导出仍经ExportWorkspace→队列/RenderJob→AdvancedRenderer。完整透明层使用随包Headless Shell、一次bundle/browser和最多4个Remotion页面；`render-overlays.mjs`通过公开renderMedia生成原质量ProRes4444。`export-browser.mjs`用全新Chrome合成中文页读通用字体，在页面导航前设置同一CDP字体偏好，避免NSimSun/Courier默认差异，不改作者字体栈。CSS时间驱动等待当前animation对象pause完成，拟合缓存按对象身份失效；延迟且结束时间对齐cue尾的有限动画作为退场处理，避免retrieve/grab命名被当作入场而再次压缩。跨浏览器像素一致还须辅以作者保持段/退场时序断言。缓存key包含代码、浏览器身份、字体与props，SHA256侧车校验损坏，最终压缩overlay缓存保持2GiB淘汰预算；临时全尺寸PNG尚未纳入该全局上限。当前Remotion ProRes先落PNG后编码，未采用有风险的无界内存帧队列。

完成页的元数据与640px封面随完整解码校验一次获得，`RenderJob`内仅作瞬态receipt，队列持久化剔除新字段。`record_completion`为当次调用建立receipt并跨prepared job、递归和编码回退共享；`publish_output`在最终原子发布后冻结monotonic耗时。未发布异常清除receipt；发布后的观察通知/临时清理异常只记录completion_warnings，不抹成功事实或触发编码重试。不覆盖模式用Windows rename/POSIX同卷link原子争取目标路径，显式允许覆盖才os.replace；初始exists仅用于提前报错。平均码率优先ffprobe最终容器format.bit_rate，以真实文件bytes×8/format.duration做1%交叉校验，不符则用计算值并记录差异/来源；不用视频流目标码率。GUI只读匹配当次output_path的receipt与小图，不回退到当前设置或上次任务数据。完成页宽屏两栏底部对齐到输出路径，全宽均分60px主按钮及同形式次操作；窄窗上下排、可滚动。125/150/200%及冻结结果见本轮[name/playhead/receipt计划](../exec-plans/active/2026-09-12-name-playhead-receipt.md)。

导出子进程的取消/watchdog独立于stdout读取：50ms检查取消，调用既有`stop_process_tree`回收Node、Chromium、编码器。静默ProRes阶段不会因没有新日志而延后处理取消；退出时抛InterruptedError，已存在成片保持不变。

2026-09-11追加：Web主题runtime默认建立整视频尺寸的`.wt-cue` containing block，作者root CSS仍可覆盖；字体先加载再测量，不自动缩字，overflow记录不改作者数据。Web appearance的字号/描边/spacing保留1080p作者单位，HTML vh/Remotion tokenStyle单处换算，禁止compile层再乘预览比例。fontWeight沿原appearance可选字段传递，full-face Heavy按真实字体表为900。生产`web_caption_preflight`在完整HTML序列前检查首句/最长句的alpha像素，空层明确失败，不能只用MP4可解码当作字幕验收。

2026-09-11 预设/导出修复：`font_metadata` 读取真实 OpenType name/OS2，`font_system` 与 `resolved_caption_style` 共用；Heavy full face 的旧缺省身份保守补齐900，显式选择不改。`preset_application` 只合并原始字段，几何复用原 cue，明确选择才覆盖；不再在样式操作中缩字号或拆 cue。生产 `export_media` 使用独立顺序 PyAV 解码和真实PTS预检，避免 EOF 覆盖已取到帧；原样单V1证明后直接持久FFmpeg，静态高级图缓存真实字幕像素，HTML动效仍逐帧生产渲染。输出完整解码后原子发布，真实合成阶段单独显示。见 [ADR-0027](../adr/0027-authored-fonts-and-production-decode.md)；源真实成功，冻结证据在当日active plan更新。

2026-09-11 档案校验：`live_diagnostics.semantic_text_runs` 只计实际占位符正文，排除 `aria-hidden=true` 材质/残影副本；作者声明 `data-semantic-text=true` 时优先该正文层。可见度累计全部祖先，不能把隐藏正文当成通过。GSAP 入/出场按共享编译器实际命中正文的 `motion_map.affects_text` 与唯一 paused timeline 校验，CSS 主题仍走既有动画证据；两种路径均需真实六帧像素变化、短/长句与安全区通过，不能只靠动作声明。

2026-09-11 cue边界：active_cue_ids只更新表格专用paint role与时间轴局部矩形，selected_cue_id归人工。selection-only revision共享已冻结内容；当前及后续两cue的样式、路由、hash、Web HTML在PlaybackCaptionCache后台准备。主题页面跨cue保留，六组DOM节点池、时钟暂时越界不退出、温热Web不再重复Qt备用光栅，首帧PNG后台解码。性能/浏览器捕帧/实际WGC三类证据独立，详见ADR-0025。

2026-09-11当前：所有新主题请求由caption_creative_pipeline保存原始prompt/参考hash，接收三份作者自有DOM/CSS/MotionSpec；安全适配不重新设计，无本地结构枚举回退。真实预览进入VISUAL_REVIEW，只有绑定当前源码/参考/图片hash的实际看图审核才能开放三稿选择；默认不自动应用。旧三稿全部用户3/10负例，明确认可的Balatro历史作品单独记录。共享字体布局按真实最窄祖先测量；共面描边先flat合成再投影。详见ADR-0026，旧ADR-0024只保留历史与旧设计恢复兼容。

2026-09-16：已保存的原始响应可从正常文件框继续，限定原 Provider/模型、原文 hash 与两次显式继续；已技术通过的三稿逐条重验后复用，不重复整套调用。复合 motion selector 仅在原 DOM 匹配节点集合完全相同时转换为既有单 class。实际视觉审核保留全部三稿及拒绝原因，只开放通过候选的按钮，下游应用再次核对所选稿审核和源码/图片/参考 hash；不能借失败同伴绕过单稿审核。六帧末帧在合法文本退场晚于固定抽样点时按绑定动画区间取样，像素差阈值不变。详见 ADR-0036。

本日材质返修：creative-source-2将实际打包/系统字体名、用户revision_feedback与材质原则传入新请求；ColorRole检查数值范围，配色比例不再写死。透明外画布与实体物件分离，保持纹理须作用在字面，禁止无依据的大幅固定计分。MotionSpec v1兼容新增breathe专用repeat(0..24)/yoyo、steps(2..32)、backgroundPositionX/Y；区间覆盖所有循环，runtime缩短单次duration，短cue每次至少120ms以限制循环密度。Python/Remotion将字体栈每个命名字体加引号（Cubic 11数字名不能裸写），同字节Cubic随离线资源分发，保存格式未变。

2026-09-10追加：RenderCueDTO/持久化保留base_preset_id与appearance_generation；ASS与VisualCueSnapshot共用ResolvedCaptionStyle和缓存字体测量。VisualGraph使用max-content/nowrap，Web显式fonts.load→测量锁定→显现。审核Enter先提交并切行，seek/检查器按generation延后，人工文本独立持久保护。边界见ADR-0023。

2026-09-10用户更新V3规则：`optional_motif`将404/缺失/不合格角色转换为omitted，不再阻断静态排版/材质/构图；`resolve_motif`仍可单独严格核验资产。三无角色结构由DesignSpec颜色/填充/边缘/材质实际编译；legacy preview不再因“透明”删除局部底板，hero提示词也明确元数据不能代替图层。已交付三静态稿及12帧检查，选中id为空，未替换正式主题或创建新动画；正式生产应用/MotionSpec/成片仍待用户选择后的验证。

## 2026-09-10 四回归追加

快捷键只保留入布局的顶部入口；旧无parent键盘按钮不得存在于_hub_toolbar_hidden（进入Studio会统一setVisible）。冷启窗口验证必须断言仅主HWND，不能只做前后集合不变。管理表的控件wrapper按FontMetrics/minimumSizeHint和QSS外部cell padding动态定列/行，单行片段居中，多行QTextLayout全高换行。

filmstrip-v3按源时间pixelsPerSecond选择125/250/500ms及1/2/5/10秒等离散LOD；key包含媒体path/mtime/size、准确ms、128×72与LOD。paint只读内存，旧LOD最近粗图持续显示；后台持久PyAV容器，初始代表关键帧后按时间顺序细化真实PTS，已有粗图时直接精确解码；generation取消过期任务并关闭旧迭代器。只视口±15%预取，无idle全片扫描；disk JPEG/元数据均后台处理。

display_timing的短交接策略以帧间隔和局部词/时长推导误差窗，MOSS交叉/单声道连续VAD不能独立证明同时发声；优先最近词/VAD边界，否则收口到下一cue的帧边界。原声学字段不改，打开旧工程用单个可撤销命令修正cue end并自动保存；用户撤销状态尊重保存。较长不明确交叉保留review而非伪称真叠说。Web活跃范围为[start,end)，不再+400ms，迟到帧同时核对其时间和当前播头；React cue end删除节点并卸载Motion context。普通ASS消费相同数据，格式自身量化为厘秒。

## 2026-09-10 V3静态视觉契约（资产门尚未通过）

`theme_design_spec_v3`定义透明画布与局部底板分离、颜色职责/渐变停点/填充/多层边缘/阴影/材质、独立轮廓/语义/动作隐喻、安全区与可信PNG/WebP资产。`theme_art_direction_v2.validate_art_direction`兼容带visual_contract_version=3的design；`web_theme_compiler.prepare_static_v3_options`是显式本地静态入口，消费图层与本地字体、保留placement外层，先检查全部资产再返回三个HTML；无Provider调用、无自动选择、无MotionSpec。默认V2 UI生成及共享GSAP运行时保持兼容。本轮内置imagegen404导致三计划资产均pending，未发放英雄帧/浏览器视觉通过结论，详见示例README与active plan。

## 2026-09-10 说话人恢复与编辑控制

人工确认追加：管理页按原始段边界展示最多3行带时间码片段（软换行/末行省略/完整tooltip），同主题斑马纹、选中/hover/修改态区分；摘要给出确切本地轨道/cue数及未确认标签。S06等未决候选不再阻断S02/S03应用。一次QUndo事务保留raw ID及原文；display_labels与默认speaker.name映射独立编号，实名保持；Qt回调异常回滚并显示具体失败。

默认拖动吸附只消费可见字幕边缘、视频/音频素材边缘、视频切点、播放头及用户标记。删除波形最低幅值和字级/语音证据的隐形候选。进入门固定8逻辑像素，以真实内容区宽度换算，移除25ms最低门；脱离14像素，Alt临时禁用。

快捷键设置为`ShortcutSettingsPanel(QWidget)`，由启动时建立的`context_stack`与已有工具页切换。无SpringDialog、DialogSurface或exec；编辑期间抑制Studio全局/原生快捷键，保存后更新既有设置和命令表，取消恢复原页。只改变工具页，不改变视频parent、canvas或媒体。正常入口实屏验证必须断言截图区域属于当前Studio HWND；其它前台程序的非黑像素不算证据。

说话人管理保留原改名/颜色/合并页，增加 MOSS 原始候选页：统计、时间分布、主要/节目/忽略/待确认、显式 2–4 秒 1× 试听（结束恢复手动倍率），以及一次可撤销的缓存恢复。候选保存在 generation_metadata，已有字幕和原始声学证据保留；新增段为本地原文待复核结果。

**2026-10-18 说话人管理改成一人一张卡（取代上面两页表格）。** 打开后每位说话人一张卡：名字直接改（Enter、失焦、换卡或关闭时一条 `SetSpeakerCommand`，输入法组字中不提交，空名保留原名）、色点选 12 个预设色或「更多颜色…」、★ 主播、👁 显示、▶ 试听代表句（同一按钮再点停止）、点时间条任一段从那里试听；识别来的标签多一排「主要 / 游戏声 / 忽略」和「合并到 ▾」。用途**立即生效**：`speaker_recovery.apply_candidate_role` 只移动这一个标签的字幕——它自己轨道上的、以及按旧用途被送到别处且仍在那里的缓存字幕——其他标签、手动改过归属的字幕和删掉的字幕都不动；忽略时把当时轨道上的字幕存进 `cue_cache`，再选回来就原样回来。整个工程由 `RecoverSpeakersCommand` 一步撤销。合并到另一个仍有自己轨道的识别标签写成 `merge:<标签>`，合并到别的说话人走原来的 `organization_command`。只有从「选择本素材 MOSS 缓存…」读进来、工程里还没有候选记录的旧工程，才保留「先选用途、再按从缓存重建轨道」的整体重建（`rebuild_selected_speakers`）。批量整理（归入游戏背景声、设为主要、恢复原归属、删除身份、删除人物及字幕）在「多选」里；MOSS 缓存、重新识别、全部合并单轨、按原始发言数整理收在「更多工具」。卡片与样式在 `studio/studio_speaker_cards.py`。工程格式和识别结果 schema 不变。

**2026-10-18 导出字幕对话框改版。** `SubtitleExportDialog` 用格式卡片（每种一句用途）、「合并成一份 / 每人一份 / 两种都要」与「视频旁边 / 工程 exports / 其他文件夹…」两条分段选择、中间省略的短路径加「打开文件夹」，并用 `studio_subtitle_export.planned_subtitle_files` 列出会写出的文件（已有同名会标“会替换”；语言层永不覆盖，会标“另存为新编号”）。工程有译文时多一行「原文 / 译文 / 双语」，与导出页同一套 `export_language_layers`。工作台（Ctrl+E）以 `export_on_accept=True` 打开：对话框自己写入、回读检查，失败留在原画面，成功后换成结果页（复制路径 / 完成 / 打开文件夹），不再另弹信息框。首页完成页的 `CompletionExportDialog` 用同一套部件（`exports/subtitle_export_widgets.py`），说话人改成可点的标签，导出后仍关闭并由完成页列出文件。

字幕边缘命中先于块体/框选；完整块高、边缘内外各10逻辑像素，重合按最近边缘选。悬停及拖动使用水平双箭头与整边高亮。吸附保留原候选/阈值算法，退出阈值为进入阈值的1.75倍；目标线、类型/时间、源/目标边高亮在松开/取消清除，Alt临时关闭。吸附目标必须满足50ms最小时长，不能新制造同人邻块覆盖。

顶部批量替换与快捷键设置复用既有页面/数据源，审核与剪辑助手移入overflow。L临时倍率 `_shuttle_rate` 与手动 `_manual_playback_rate` 分开；`_shuttle_speed`继续作为既有视频/音频图接口消费的有效倍率。暂停/停止/EOF 清临时倍率为1×；手动倍率普通暂停保持。`_rate_transition`防止调速内部暂停被误认成用户暂停，同步提交UI、视频Clock与音频图请求，独立音频进程异步确认。

## 2026-09-09 双轨与主题恢复

- 音频主轨只在 `audio_graph.capture_audio_graph` 裁决一次，播放层 `consume_resolved` 消费已解析 segments；瞬时选中片段不再删除持久化选轨保留的输入。进程内 ring 保留分轨 float32 输入的能量/格式、输出设备ID与音量；IPC仅承载控制/遥测，PCM在音频端点进程内混合。Windows会话静音在独立线程只读采样并提示，不自动覆盖系统设置。
- 高保真像素计数与alpha边界使用NumPy批量计算，阈值/步幅/边界语义不变；避免GUI逐个调用QImage.pixel。LIVE基线尚不存在时按既有无基线规则处理，不因缺属性抛异常。
- `theme_generation_policy` 分离概念300秒、代码900秒与240秒无活动时限。subtitle专用有限提示只传brief、选中一个concept、正文/时长/尺寸/安全区，去掉重做候选、暗角和大底板要求。compiler拥有阶段取消，GUI展示最近活动与请求ID。完整assistant多文本块覆盖partial前缀，合法分节主题无需等EOF；错误区分无正文/无活动/总限，原始流脱敏保存。
- 候选选择器与单独代码重试保留原Provider设置；北极熊本地模板需显式点击，复用六帧/中文/透明安全区/应用/独立导出校验，并在UI和档案notes中标注本地降级。没有静默模板回退。
- 同元素的延迟退场使用forwards填充，避免backwards/both在等待期覆盖入场。仅碎雪或镜片运动不能证明字幕入退场；本地模板审计同时检查实际六帧整簇Alpha峰值与保持段原生mpv截图。

## 2026-09-09 四项P0限时修订

- RendererService与Remotion CLI固定使用`tools/node/node.exe`及`renderer/process_policy.cjs`，无PATH回退/继承NODE_OPTIONS。preload统一隐藏Node内部子进程，服务只监听127.0.0.1。Python进程日志默认后台排队，记录命令、动作、PID/PPID和新可见窗口；系统权限窗口仅观察，不获得进程清理资格。ProviderService.login需要UI点击标记，预览/播放不调用登录。
- AudioProcessBridge以连接身份+endpoint generation隔离旧接收线程，死亡/断管/ACK停滞触发有限恢复。恢复沿带单调时间戳的当前Clock请求推进source_ms，保留视频进程。PCM feeder只有当前process/ring generation可写EOF/错误；非零退出可以恢复，正常EOF保留尾音。amerge分离声道按最长已知片段补齐，最终仍由单一设备混音。
- StyleController的单编辑draft跨越Command同步刷新；控件加载使用QSignalBlocker，阴影读取当前cue.style_id的recipe，避免基础预设ID吞掉丰富阴影。Enter/失焦/短debounce共用一次提交；不支持数值覆盖的Web主题控件禁用说明。
- Theme Compiler每次concepts/theme_code/validation/render/review/repair调用有独立ID、开始/最后输出、状态和时限。概念立即保存并经queued signal展示；代码重试复用冻结concept、工程、scope和同模型设置。Provider/Renderer错误分开，完整JSON可终止所属CLI后进入校验，禁止截断JSON与隐式主题替换。详见[ADR-0017](../adr/0017-owned-render-processes-and-stage-recovery.md)。

## 真实长工程与主题设计链（2026-09-09）

时间轴仍以SubtitleProject为真相源，cue区间索引只查询可见范围；波形LOD使用mmap与有界tile缓存。pan只更新viewport，scrub采用单在途粗seek和latest-wins目标，release一次exact，播放不等待远处缓存。静态底图复用，窄cue省去不可读文字布局；异常freeze/JSON日志移出GUI，主动向后seek不当异常。

V1仍由mpv呈现，V2/V3经独立PyAV子进程解码：Windows先探测真实NVDEC帧，不支持时回CPU 8线程；16原生帧decode-ahead、最新命令/图像单槽。真实PTS只减container origin，经ClipTimeMapper映射，倍率变化不重开容器。仅选中帧下载/转换，复用2线程VideoReformatter；转换尺寸按viewport×DPR×transform限定并校正SAR及DISPLAYMATRIX。单个全幅无变换不透明V2直接交mpv GPU缩放，其他图层后台QPainter合成。generation与decode epoch共同隔离seek旧帧，收到的Clock锚点最多外推500ms。视频和原生字幕各有私有发布双缓冲，ACK前不复用或关闭，GUI不写整图文件。见[ADR-0019](../adr/0019-preview-frame-composition.md)。音频端点、图和最终导出不变。

首帧转换不得为去除stride padding而加载NumPy：以memoryview逐行打包，旋转/镜像用Pillow。真实冻结GUI的某些viewport宽度曾在to_ndarray隐式加载NumPy二进制模块时卡过5秒heartbeat；512等无padding测试不能覆盖。冷启动、非对齐宽度与实际GUI尺寸必须分别验证。预热与正式活动clip采用同一已解析索引路径、同一seek generation，避免边界再次打开原FLV。

ThemeDraft冻结请求、工程、文案、speaker、scope、模型和规范主题hash。新Compiler只调用当前模型：结构brief→三份DESIGN与静态英雄帧→显式选择→有限MotionSpec→代码门→真实六帧与长/短中文→最多三次定向修复。渲染故障保留主题供重试，不生成fallback；当前传输不支持图片时明确未视觉模型复核。状态机覆盖生成/渲染/应用/导出、阶段时限、取消、旧回调隔离；工坊只取消其自有请求，纯导出不改工程。

工程样式应用与设计草稿身份分离：存在当前project的request-owned草稿时，单cue/两种范围应用均不能替换pending。批量部分失败保留冻结pending与已验证hash，显示apply_error并允许重试/导出；工坊READY只称已验证，不误称已应用。

每个LIVE消费者拥有私有无头window/page，共享browser；导航重置screencast，seek激活所属页。HTML与Remotion共用动画时序拟合，100/300/500ms保留读字保持段。Remotion初始CSS即暂停，render阶段登记截图屏障，layout effect完成seek后释放，防止首帧与连续帧竞态。SVG本地id保留；默认根样式不覆盖作者bottom/left/transform，不额外包一层改变flex。

原子档案先写staging→重读JSON/HTML同hash→加载实际HTML六帧验证→rename发布；失败不留下半档案、不继承旧成功路径。原稿全文和每层结构/像素证据可诊断，失败仍保留已应用样式。见[ADR-0016](../adr/0016-immutable-theme-drafts-and-browser-frames.md)。下文2026-09-08所述旧ffmpeg rawvideo与无ready驱动以本节为准。

## 登录、就绪门与设备音频（2026-09-08 第69次修订）

`StudioReadiness`在现有页面的原生子遮罩内按工程、时间轴、播放器、音频、字幕、首paint六个实际阶段计进度；工程读取/mpv创建移至后台，GUI装载分段，失败显示阶段与重试/返回。驻留同工程重入复用ready；实际关闭工程→Home→重开另记warm墙钟，不以驻留0ms代替。就绪直接撤下静态遮罩，100–150ms淡入尚未实现。首次交互仍需单独测量，遮罩出现不代表性能已通过。

`audio_graph`是默认0dB及所有增益工程共同的可序列化输入：asset/clip/Vn/An身份、裁切、gain、mute/solo、顺序和已解析时间段。preview/export分别编译同一图，transport倍率只属于预览。`StudioAudioEngine`默认通过经过临时认证的命名管道连接隐藏音频进程；现有ffmpeg/float混音/5ms gain斜坡/80ms原生缓冲和单QAudioSink归该进程所有，避免GUI的Python锁阻塞WASAPI。观察值合并发送，GUI不消费也不阻塞音频；唯一presentation时钟仍是mpv/PlaybackClock。见[ADR-0013](../adr/0013-shared-audio-contract-and-output-gain.md)、[ADR-0014](../adr/0014-isolated-audio-endpoint.md)。

G使用不覆盖native视频的对话框。拖动数值在临时gain映射试听，Shift细调/Ctrl粗调；应用一次AUDIO_GAIN事务，取消立即恢复，不重建视频或解码。V2保留ffmpeg worker，连续播放不把GUI心跳延迟推断为seek；PlaybackClock.seek_generation始终作为显式seek身份，暂停不创建seek。同代际跨pipe epoch也拒绝重复/回退PTS；整数毫秒PTS采用向上取整的半帧容差，避免333/367ms夹住350ms而漏帧。暂停保留请求锚点直到下一个显式意图，不由后到heartbeat再校正。

Win32原生键盘过滤器复用模块级MSG结构/POINTER类型，不再每条Windows消息污染ctypes全局指针类型缓存。临时parentless控件在真正Show、明确窗口所有者后应用完整QSS。波形密集min/max轮廓关闭覆盖抗锯齿后恢复原QPainter hint，其余绘制和手势不变；无观察值的mpv心跳直接返回，不在GUI同步读属性。

Web原始帧采用可复用mmap双缓冲，mpv ACK后才复用对应槽；CDP everyNthFrame在pause→play正确更新，actor按生命周期成对申请1ms计时精度。CDP/解码/复制/写入/ACK仍单独采样。登录进程则区分官方Codex可见新控制台与AGY无参数隐藏EXE；共享登录锁阻止重入，失败/取消复查已有会话，错误纯文本显示，真人OAuth不纳入自动化。

## 本轮实时编辑与显示契约（2026-09-08）

时间轴使用独立`CueInterval`临时边界，指针事件经下一次Qt绘制合并；缓存静态背景后只重绘字幕轨、临时时间与吸附引导线。鼠标阶段不改变工程对象、Undo或正式ASS/LIVE编译；release一次`EditCueIntervalsCommand`，Esc恢复。`CueTimingPreview`预热共享快照与`compile_live_scene_cached`的场景；网页cue继续使用原HTML页，仅改变cue-local时钟与DOM时长，迟到帧不可越过临时隐藏边界。

LIVE输入绑定与动画输出分开，以generation+snapshot拒绝迟到结果；正文、描边、阴影由同一前景发布。`LiveLayerCache`裁剪原点始终为物理像素，恢复完成后再设置DPR；125%–200%逐图层比较防止阴影被二次缩放移出画布。tracking重绘包含文字及effects，保留`LiveLayerImages`的snapshot元数据。

Web页按真实视频区域物理像素渲染，跟随PlaybackClock，有限/无限动画同时寻址，无逐动画ready或生产demo重播。PNG后台解码、最新帧合并，mpv确认上传后才复用双缓冲文件；透明帧用透明像素覆盖旧内容。Qt截图镜像共享已解码图像。源码与冻结性能仍需分别测量，发布/上传ACK频率不等于显示器扫描帧率。

## CLI provider 状态与请求诊断（2026-09-08）

OpenAI Codex CLI 是独立于 OpenAI API 的服务项。只使用本机官方 CLI 的 login/status/logout、app-server model/list 与 exec；主动登录显示官方控制台，可取消；应用不读取凭据文件。exec 使用独立临时目录、stdin 提示、read-only/ephemeral/ignore-user-config/ignore-rules，禁用 shell、浏览器、扩展和代理工具；JSON Schema 文件及本地 jsonschema 校验后仍进入现有设计/Graph/HTML/CSS 安全管线。CLI 功能从 exec help/features 检测，模型及图片声明来自官方 model/list，不能用 API 模型清单补空。运行时身份跨 group/polish 按实际 CLI 模型共享，目录刷新不改变空选择或手输模型。

Home EndpointEditor 与 Studio AI 面板均通过 ProviderRegistry → ProviderService → AIClient → 同一有效配置的 adapter。运行时身份只含 provider/profile/endpoint，不含无关窗口选项；模型身份包含 High/Medium 原始 ID。CLI 生成直接进入真实模型请求，避免在设计前重复执行短 timeout readiness。Antigravity `models` 是独立目录服务，成功不代表认证成功、失败也不撤销已知可用的会话。最近模型与手输选择合并，当前选择始终保留。

CLI 进程路径统一排空 stdout/stderr、捕获首字节、取消进程树；诊断在进入日志前脱敏。版本、spawn、session、models、首字节、完整响应、schema 七阶段中，没有执行的阶段保留 not_run，不虚构为零耗时。Studio 显示共享缓存年龄，后台探测以 generation 丢弃过期结果。

2026-09-08 已实现：时间轴临时边界由`CueTimingPreview`持有，release由`EditCueIntervalsCommand`一次提交；正式cue与autosave不接收mouseMove修改。LIVE绑定身份与动画合成输出分离，render generation拒绝A→B→A迟到结果，Geometry刷新不能重发旧图。Applied Graph在暂停/播放均由LIVE持有。

Web实时链按ADR-0012采用RendererService共享浏览器、每个消费者独立页面。`LiveWebPreviewWorker`单线程单在途、重读最新PlaybackClock；换文案/时长仅替换cue DOM。暂停精确静帧、播放screencast，worker/content/generation贯穿Qt收帧与发布。旧整段条带录制已退出生产链；LIVE启动不再等待导出bundle。预览/导出均以全composition作为`.wt-cue`坐标系，设计单位与字体按1080高参考缩放。第69轮源码/冻结mpv上传ACK间隔p95为30.1/28.9与28.1/29.1ms，达到40ms，但冻结30操作最大254.1ms仍略超250ms。短稳态窗口不等于显示器扫描或长时Web帧率，KI-25保留操作长尾限制。

> 深入 Studio、播放、特效渲染、时间轴时读本文。总览见根目录 `ARCHITECTURE.md`。
> 事实源：当前代码 docstring + 被测试锁定的行为（P7→P9B、P23→P25.3 系列轮次收敛后的状态）。

## 组成

2026-09-08 Studio 二次人工反馈修订：
- 五主题同时覆盖 `timeline_theme` 自绘区域、Studio QSS 与复用菜单。临时根控件加入布局后归还完整 QSS 所有权（ADR-0010），避免字体选择器保留奶油色。菜单使用不透明表面与主题 SVG 箭头/勾选，审核卡由 `design/studio_qss` 统一字体/状态。
- 字幕变换是临时 LIVE 前景：24ms 合并定时器只在未运行时启动，连续输入不饿死；基于已有栅格做平移/缩放，保留物理像素与 DPR，期间不重新编译 ASS 或写撤销栈。提交生成一个事务，取消/结束恢复渲染归属。
- 隐藏画布撤销发布资格；普通字幕的迟到 LIVE 结果不得在 ASS 恢复后再次发布。多轨/纯音频中提升的普通字幕也进入 cue 样式失效链，撤销会重新生成前景。真实 mpv 像素同时检查单轨和多轨拖动/提交/撤销。

2026-09-08人工反馈后续：外观主题由窗口QSS根持有，Fusion仅安装一次，隐藏页在Show时补刷新（ADR-0010）；新增grape深葡萄紫/酒红/粉白，保留既有plum暖夜炭。
- 适配下拉是画布预设：重置位置/锚点为中心、缩放1、旋转0，保留透明度；contain/cover/stretch共用`layer_geometry`，主轨非默认变换也进入真实合成，支持撤销和持久化。
- `studio_track_gain`提供G和轨道菜单分贝调节，范围−60…+24 dB；AV关联轨共享An增益。增益存储在既有studio_state扩展映射，默认0，事务通知音频/时间轴/自动保存。第69轮所有工程（含未设置G的默认0dB）均通过共享`audio_graph`捕获实际路由，已移除绕回原media_path的兼容分支。
- 起播及热切速等待音频80ms预缓冲与叠加首帧，等待期间时钟暂停；请求可取消，正常EOF排空ring/sink，不再按旧的运行时钟丢首段PCM。AAC近起点避免输入seek重复priming，1×直通，变速滤镜刷新后裁回请求长度（ADR-0011）。

2026-09-08 播放进程化、导出与一致性修订：
- 默认`secondary_video`转发至`secondary_video_process`；`video_decode_pipe`控制线程拥有ffmpeg子进程，rawvideo BGRA管道提供背压，完成帧邮箱容量1。seek/换源/变速推进epoch，旧帧不发布；有限重试与看门狗，关闭kill/join。旧Qt后端仅留在显式legacy对照测试，生产不加载。
- 叠加解码直接读原始素材，不再依赖WMF兼容转码。主时钟仍属mpv/PlaybackClock；预览尺寸上限1080p。非normal混合或V1抠像时，将V1也纳入合成以取得真实底色。
- `studio_performance`提供Ctrl+Shift+P性能页，500ms采集时钟、逐片段解码、合成及autosave统计，支持复制JSON，隐藏即停采样。发布fps为最近2秒窗口，P95为有界历史样本，均不等同显示器扫描帧率。
- `video_export`在导出创建/入队时捕获完整视频图，按片段时间映射与层级逐帧共用预览几何/RGB抠像/混合算子，FFV1范围中间视频进入Native或Advanced最终链。临时文件与进程随取消/异常清理；保留原音频行为，成本为额外CPU与临时磁盘。
- revision捕获禁止活动编辑事务，完整dataclass图经不可变DTO再写盘。autosave按页会话隔离，锁内generation防迟到写；信封校验完整图摘要和恢复前后轨/clip数量。旧格式兼容；跨实例只保留独立快照，不自动合并。
- `design/studio_qss.py`以`StudioComponentTokens`生成时间码、样式属性折叠组、运动预设、媒体搜索与性能页样式；对应选择器从legacy和retheme覆盖层移除。剩余低频legacy规则继续渐进迁移。

2026-09 原生呈现修正（[ADR-0006](../adr/0006-native-video-compositor-presentation.md)）：
`VideoCompositionScene` 合成次视频后通过 `MpvCanvas.publish_compositor_overlay` 发布到 mpv，
仅 Qt paint/grab 不足以覆盖 `--wid` D3D 画面。槽位为视频0、字幕1、字幕交互2、视频交互3，
统一输出预乘 BGRA。视频新帧直接发布，避免WM_PAINT合并限速，目标跟随源60fps；隐藏/离场清理槽位。
次视频按最新源时间请求帧；暂停保持目标帧，恢复沿唯一时钟推进需求。
片段入场前1.5s预热，有限保留解码器；GUI定时读取最新完整帧后拥有独立QImage。
音频同步携带项目时钟代际与源映射代际，向后seek和同源剪辑跳变也会清理旧PCM队列。
合成器有次视频时普通字幕复用 LIVE 前景，否则恢复 native ASS；以真实屏幕和 mpv 截图双验。

2026-09用户验收调整：Studio占满主宿主宽度，消除额外左右18px边距；视频面板分为
运动、透明度与叠加、绿幕抠像、声音与混音；运动组采用同行标签及相邻 X/Y 控件，等比链锁跟随缩放行。
应用设置新增高级设置页，编辑主界面原有识别/输出/缓存控件的副本，保存时沿用原控件和设置逻辑。

2026-09-07 性能与导出预览修订：
- 活动素材路径按工程/路径缓存，避免每帧 Windows `Path.resolve` 磁盘查询；缩略图源身份同样有限缓存。
- 静态波形路径按缓存对象、源区间与视口坐标缓存，换工程释放；仅播放头移动不重读波形文件。
- 同值片段选择不触发合成器 repaint；实时 V2 合成栅格上限 1920×1080，由 mpv 缩放呈现，编辑坐标和最终导出分辨率不变。
- 合成层从当前 mpv 画布尺寸计算等比显示区域，并监听画布 resize/show；导出借用画布时关闭视频/字幕编辑手柄，归还原 QGridLayout 单元格并断开导出监听。
- Hub 首屏复用最近元数据；工程及恢复快照扫描在线程中完成，主线程接收结果后按内容/布局签名刷新。缩放窗口不重新扫描文件。
- 页面布局收敛只处理可见后代，隐藏页面在进入时自然排版。

Subtitle Studio 是独立编辑工作台：视频预览（mpv）、当前 cue 编辑器、波形时间轴、cue 列表、
样式面板、AI 改写流、术语/说话人管理、复查（Review）与压制导出（ExportWorkspace）。

| 家族 | 代表模块 | 职责 |
|---|---|---|
| 工程模型 | `studio_project.py` | `SubtitleProject` / `StudioCue` / `StudioMedia` / `SubtitleStyle`、`save_project` 原子写、revision 微调 |
| 主页面 | `studio_ui.py` | Studio 页装配 + **save/autosave 必须留在这里**；约 2.5k 行，其余拆出 |
| Widget 层 | `studio_workspace` `studio_timeline` `studio_cue_table` `studio_style_panel` `studio_media_pool_ui` 等 | 各自独立的 UI 区块 |
| Flow/Mixin 层 | `studio_video_flow` `studio_playback_flow` `studio_edit_*` `studio_media_flow` `studio_ai_flow` `studio_ass_flow` `studio_advanced_flow` | 行为逻辑 mixin，按流拆分 |
| 播放 | `studio_mpv.py` `playback_clock.py` | mpv Win32 HWND 嵌入 + JSON IPC；单一呈现时钟权威 |
| 视觉 | `advanced_live_renderer` `advanced_renderer` `renderer_service` `visual_runtime` `live_layer_cache` | 双渲染器（见下） |
| 样式/动效 | `style_recipe` `style_resolution` `effect_dsl` `motion_library` `art_direction` `style_library` | VisualStyleRecipe（参数化）→ 双渲染器一致呈现 |
| 导出 | `studio_subtitle_export` `export_presets` `ass_compiler` `ass_compile_actor` `studio_render_queue` `video_compositor` | SRT/ASS 导出与压制；**压制成片走 ExportWorkspace，不是 RenderDialog** |
| 服务 | `media_service` `provider_service` `renderer_service` | 常驻进程内 broker（HTTP/CLI AI 适配、Remotion 客户端，JSON-lines 协议） |

## 播放：单一真相源规则（P25 收敛）

- **`playback_clock.py` 是唯一的呈现时钟权威**：所有播放位置消费者（时间轴、overlay、波形、cue 高亮）
  从它派生，不得各自读 mpv 状态。
- **transport 同源**：播放/暂停/seek 状态从 active service 派生；UI 不得维护第二份播放状态。
  历史 bug "idle 假 Playing" 的根因即进程死亡 → timer 静默停 → UI 状态与真实源脱钩；修复模式是
  source-dead 检测 + revive 路径（源死了要恢复，不是只停 UI）。
- `studio_mpv.py` 封装 Win32 HWND 嵌入与 JSON IPC（`_send` 在 mpv 未运行时抛错，调用方必须处理）。
- 原子 playhead 恢复：loadfile + start 参数，不用 seek-after-load 竞态路径。
- **剪辑时间域不变量（2026-09-04 三十轮）**：主轨播放时 mpv 画布的时钟/seek/钳制/EOF/seek-ack
  门控种子全部在**源时间域**（`set_project_time_mapping` 仅副轨 multitrack 启用），因此画布时长
  必须是**源时长**——`_refresh_edit_playback_state` 只在线性（timeline==source）序列才允许用
  时间轴总长 override 画布时长；非线性（剪过）序列 override 必须清零。时间轴总长只属于 UI 层
  （slider/播头/`timeline_duration_ms`）。位置回报 `_position_changed` 负责 source↔timeline 双向
  映射（越界自动桥接 seek 下一段 source_in；越过末段=时间轴终点→暂停+EOF）；`_seek` 与工程打开
  恢复（`restore_source_seconds`）负责 timeline→source。违反该域约定历史上产生"剪头后剩下的
  时长是素材 0~N 分"+seek 乒乓+假 EOF 循环三连（三十轮七修根治）。

## 视觉：双渲染器管线（P9B 收敛）

原则：**近似 > 缺失**。用户进 cue 的瞬间必须有字幕，高保真后台准备。

```text
AI/样式应用 → VisualStyleRecipe + MotionRecipe（参数化，单一事实源）
   ├─ LIVE：advanced_live_renderer（Qt raster 近似，同步立即发布）
   │    └─ live_layer_cache：按层内容 bbox 裁剪栅格缓存，命中时只重铺全画布，不重跑字形/描边管线
   └─ Fidelity：advanced_renderer（Remotion 安全边界）→ renderer_service（常驻客户端）
        └─ 完成后接管前景（暂停/静止时），恢复播放的第一个动 tick 必须重建 LIVE 层管线
```

不变量（均有确定性测试锁定，改动前先读对应测试）：

1. production cue 的 LIVE 近似**无条件立即发布**；capability gap 只降级文案（"近似预览·高保真后台准备中"），不得留空窗。
2. mid-cue 透明帧不移除 mpv overlay；只有 AFTER_CUE 相位移除。overlay 前景所有权（owner）重建必须单帧完成，
   不允许经 `none` 状态产生可感知空窗。
3. ASS 渲染与 Advanced 前景互斥：advanced cue 从 ASS 轨剔除（`ASS_ADVANCED_SUPPRESS`），避免双份字幕。
4. Fidelity takeover 不得永久冻结动画；`set_visual` 始终编译 scene，层管线可幂等重启。
5. 视觉原语与方向词汇（`motion_library`：14 方向、char_reveal/tracking 等）在两个渲染器中**同步实现**，
   新原语必须双端落地 + 语义测试（`test_p24_visual_primitives.py`、`test_p9b_motion_semantics.py`）。
6. Overlay 几何：Qt 侧集合 ≠ mpv 渲染集合；改样式不允许层回调把全画布位图重锚到 bbox 偏移出屏
   （`test_p24b_overlay_geometry.py`；像素差分 probe 见 `scripts/overlay_diff_probe.py`）。

## 视觉：Web Visual Theme 路线（2026-09-02 新增，与原语图并行）

AI 视觉设计的第二条路线：AI 直接产出**HTML+CSS 网页主题**（其舒适区），不经受信原语词表。

```text
AI（TEXT_JSON，无约束解码）→ WebThemeDocument（2byte.web-visual-theme v1）
   ├─ Python 侧消毒/契约校验（twobyteasr/caption_design/web_theme.py：标签白名单/禁外链/占位符/必需 token）
   ├─ 存储：StyleRecipe.webTheme（engine 强制 remotion；schema_version 不变，旧工程不受影响）
   ├─ 渲染：renderer/src/components/WebThemeSubtitle.tsx（固定运行时，唯一可执行代码）
   │    ├─ 占位符替换 {{text}}/{{words}}/{{speaker}}（文字内容/说话人随工程走）
   │    ├─ 外观 token 注入（--wt-font/-size/-color/-stroke…）→ **theme-first**（十八轮）：
   │    │     主题自带 appearance 逐键优先，工程快照只补缺（旧主题无 appearance 时回退快照值）
   │    └─ 动画确定性：pause() → await ready → currentTime=帧时间（stage 层用绝对时间、
   │         cue 层用 cue 相对时间），配合 Remotion delayRender——CSS keyframes 可精确逐帧渲染
   └─ 播放回退：native mirror 样式（appearance/palette 派生，含主题栈内第一个已装字体）走
        mpv ASS 近似；fidelity 帧显示真身
```

关键约束与坑（均有实证）：

1. **CSS 嵌套在捆绑 headless Chromium 不生效** → 运行时用字符串前缀化 scoping（scopeCss），主题 CSS 零依赖新特性。
2. **WAAPI pause() 是异步 pending**，紧随的 `currentTime=` 会被 pending pause 覆盖 → 必须等 `ready` 再 seek。
3. `--wt-u` = height/1080×12px（设计单位）；主题所有 px 尺寸写 `calc(N * var(--wt-u))` 随分辨率缩放。
4. stage 层全程叠加在视频上（alpha 导出）——必须低存在感；主体设计感放 cue 层。
5. 出场动画模式：`animation-delay: calc(var(--wt-dur) - 0.4s)`（--wt-dur = cue 时长秒）。
6. 内置金样例 `balatro-joker`（赌桌/CRT/卡牌扫入/金币爆散）与 `doom95`（十八轮：俐方体11号
   像素字+枪灰渐变+红点泼溅+绿 CRT HUD 框）是质量基准与失败回退；AI 契约含硬性动效清单
   （入场位移/出场/粒子/逐字阶梯）+ 十节格式（含 ===APPEARANCE=== 外观意图，字体栈指引
   像素字体 "Cubic 11"/"俐方体11号"）。headed 验证：`scripts/verify_web_theme_headed.py`、
   `scripts/verify_round18_theme_first_headed.py`。
7. 视觉验收由GPT/Codex直接检查本地真实画面并做审美判断；用户2026-10-05明确要求删除agy审美skill，旧通路要求不再适用。普通agy CLI/provider功能保持。
8. **渐变字描边只能用四向 drop-shadow filter**：background-clip:text 透明填充上叠 text-shadow
   在 Chromium 会黑字（十八轮实证，旧生成主题集体中坑）。
9. **AI 字幕工坊**（`studio_web_theme_workshop.py`，十八轮）：对话式二修 UI——真实演示带
   循环 + 自然语言 refine + 范围套用 + 恢复原始 + 档案；入口=视频画布双击
   （MpvCanvas.workshop_requested，播头 cue 优先）/「AI 特效字幕调整」卡 / AI 面板。
   该卡现为独立样式分区卡（原先挂在 I3 后整卡隐藏无 reveal 的"复杂视觉效果"卡内，
   真机从未可见——可见性断言必须用 isVisible 而非 isHidden）。
10. **Live Web Preview（十九轮，web cue 视频层显示通道）**：per-cue renderStill
    （0.5-2s/帧）追不上 1x 播放——视频层稳态曾长期停留在 LIVE 镜像（真身只在暂停
    落位闪现）。现由常驻 Chromium 页面按播头取帧：`renderer/service.mjs`
    `live_set/live_frame` 协议（页面=theme_archive_html live 驱动版，内嵌
    `__2byteSeek`；截图走 CDP `Page.captureScreenshot`，**参数形态必须复刻 remotion
    screenshotTask**：clip+captureBeyondViewport+optimizeForSpeed+fromSurface，无 clip
    报 Invalid parameters；remotion openBrowser 返回自家 HeadlessBrowser 包装——
    newPage 要 context 参数袋、无 setContent/screenshot，goto({url})+临时文件）；
    `live_web_preview.LiveWebPreviewWorker` 泵（latest-wins、暂停空转、2 连败熔断、
    offscreen 闸门）。视频层接管：`WEB_LIVE_TAKEOVER` 分支 + LIVE/fidelity 双守卫 +
    30s 熔断回退旧路径；演示带（AI 面板/工坊）同源 live 循环（首帧 <2s）。
    二十轮升级为 **screencast 推帧**：CDP captureScreenshot 有 80-135ms/帧天花板
    （读回合成器表面），实时预览的正确形状=让 CSS 动画在页面里自己跑
    （`__2bytePlay` 同步点后按播放速率自由播放）+ `Page.startScreencast` 主动推帧
    （实测 59.9fps@720p，alpha 经背景透明 override 保留），Python 泵只 poll 最新帧
    （21fps 稳态）；seek/暂停/变速=确定性 scrub 重同步（暂停响应携带种子截图——
    **screencast 必须先于 scrub 启动**，否则暂停态唯一一次视觉变化丢失）。live 消息
    抢占 still 预热（取消活动渲染+丢弃 warmers）防饿死；泵首败重载+3s 看门狗自愈。
    sub-visibility 抖动（seek 双路径评估差）由 MpvCanvas 150ms 消抖吞掉。
    **二十四轮换范式：条带预渲染（record-once → replay）**——自由播放+漂移重同步
    的模型被废弃（WAAPI `play()` 会把 finished 动画回卷到 0 重播=入场重复根因；
    暂停只发一次 pause 后任何 live_play 都恢复自走=暂停仍播根因；node idle 定时器
    不被 live 流量续期=300s 后自杀=长播静止帧根因；单 live 页被视频层泵与演示带泵
    互踩=页战争）。现在：`live_web_preview.WebStripStore`（strip=主题+文案+时长的
    完整帧序列，字节预算 LRU，默认 512MB）+ Worker 双线程（**recorder** 唯一触碰
    live 页——live_set/live_text 换字快路径 → 种子帧 live_pause → `live_play`
    everyNthFrame=1 按 1.0x（播放加速时 2x）录满 0→span+400ms，断点可续录、活跃
    条带优先抢占 warm；**回放泵**只按播头 bisect 查帧，零页调用）。暂停=精确冻结、
    seek/倒放/任意倍速=即查即得、每次播放逐帧一致、条带完成后**不依赖 Chromium
    存活**（node 崩溃回放继续）；模块级 `GLOBAL_PAGE_LOCK` 串行化所有录制，演示带
    首圈录制后墙钟循环回放（不再持续占页）。预热链：`_queue_web_strip_warm`（播放
    预取 + 范围套用后触发）→ cue 切换即查即得；冷 cue 预热窗口（live_set 1-2s）由
    LIVE 镜像垫底（每条带键一次，防与 ownership 重判互触发）；`_on_web_live_exited`
    有迟到 exited 防御（跨间隙快速往返不误杀活 worker）；GUI 侧发布门控 30fps 上限。
    生成期硬门（时间轴铁律）：`.wt-text/.wt-w` 禁 infinite、`.wt-cue` 直挂 infinite
    须 ≥2.5s 慢周期、CUE_CSS 必须引用 `var(--wt-dur)`（出场锚定字幕时长）。

## 编辑/导出边界

- **工程内识别（2026-09-05 四十二轮起为后台任务）**：`_open_recognition_sheet`
  （`studio_media_flow.py`）弹窗只负责收集选项（用途/方案/模型/词库），点击开始即
  `modal.hide_content()` 关闭弹窗，运行状态落左侧字幕列表的常驻芯片
  （`recognition_chip`，阶段+耗时+取消按钮 → `recognition_cancel_requested` →
  MainWindow `_cancel_run`）。不变量：
  1. **识别启动路径上不得残留会盖住宿主 overlay 的模态对话**（`_start_run` 预检的
     QMessageBox 曾被 ModalHost 盖住形成隐形模态卡死）；Studio 识别启动走同步
     `self._start_run()`，早退原因记 `_run_block_reason` 并由调用方落到芯片。
  2. 方案下拉与主页 `recognition_plans.plan_options()` 同源（含 API 转写）；高级配置
     每行"选择…"打开主页同款 `ModelPickerPanel`（二级弹窗=ModalHost 换内容 +
     `retain_content=True` + `_open_model_picker(on_closed=…)` 恢复一级）。
  3. **可勾选下拉 flags 必须保留 `ItemIsSelectable`**——整体替换 flags 会吞掉它，
     `activated` 永不发射（视图仍会自动勾选），摘要永远不刷新（四十二轮词库根因）。
  4. 完成语义：识别期间有编辑（`_autosave_generation` 代次变化）→ 重新加载/保留编辑
     二选；保留编辑靠 final `cue_delta` 的基线替换（dispatch(start_final) 记录
     `_recognition_replace_baseline_ids`，final delta 一次性消费）。
- **`EditSequence` 是时间线唯一事实源**：Timeline 绘制/播放/导出/保存共用；运行态经 `EditSequenceRuntime`，
  仅在保存/autosave 边界序列化；`edl://` 协议可播，磁盘 `.edl` 文件 mpv 0.41 不识别（只走协议）。
  无视频图的旧任务沿用FFmpeg `trim/setpts/concat`；当前视频图任务由`video_export`逐帧消费后接入字幕链。
- 说话人/样式/工程结构变更共享统一 Undo 栈，并原子刷新时间轴、列表与已存工程。
- **交互编辑命令走稀疏 splice（2026-09-03）**：拆分/合并/删除/新增 cue 由 `SpliceCuesCommand`
  （`studio_commands.py`）只存受影响 cue 的私有拷贝并对 `project.cues` 做连续段替换，配合
  `StateTransaction(snapshot_cues=False)`（调用方预校验 id/时序）跳过事务的全量 cue 快照——
  真实 976 cue 工程单次操作从 60-113ms 全量 deepcopy 链降到 ~13ms；非相邻/乱序等退化形态自动
  回退 `ReplaceCuesCommand` 全量路径。剃刀切分位置由 `studio_timing.describe_split` 统一解析，
  时间轴预览与提交结果按构造一致（release 一律用最后预览位置；2026-10-10 起控制器还比对预览文字，不一致即拒绝）。剃刀=悬停即预览
  （2026-10-10 起改为字幕块内两段文字+实测字条、细切线、时间尺切点标签、表头格状态，见 `timeline_razor.py` 与 ADR 0101；按下空白处锚定本轨最近 cue、切线只在本轨跨字幕动态
  重锚、空白松开可切）；合并=点选锚点后拖动方向合并/二次点击配对（不再吸收播放头处旧选中）；
  Shift+Q/W 波纹合并、合并工具键 B（存量 M 自动迁移）。
- **QC 刷新分域（2026-09-03）**：小受集结构编辑（拆分/合并等 ≤64 cue）走
  `analyze_incremental`（±2 邻域窗口）+ 风险缓存按 cue 增量更新，不再触发全量重扫
  （真实工程全量 ~1.3s GUI 阻塞曾是切分后卡死根因）；全量扫描保留给打开工程/切筛选/批量操作。
  `studio_qc` 的证据查找按秒级时间桶索引（`_EvidenceTimeIndex`），规则经 `context.evidence_by_cue`
  统一缓存（TerminologyRule 也接入，不再每 cue 重复扫 asr_evidence）。
- AI 改写（`studio_ai`）产出 style_recipe / 文本建议；修辞 token 门控；AI 来源编辑不进入术语学习候选。
  AI Provider 只允许输出语义方向 + 结构化 graph（`visualGraph` 为唯一视觉事实源，禁 JSX/JS/ASS/可执行码）。
- 压制导出（成片）链路 = `ExportWorkspace`（`studio_render_queue` + Remotion/ffmpeg），与预览渲染共用 recipe 事实源。
- **导出表单与动作布局（2026-09-06 UI 恢复）**：字段在创建时声明 `field_width` 语义，
  路径/文件名 expanding、短枚举 compact、预设/编码器 preferred、数值 numeric；主题刷新只换 QSS，
  不批量重设字段宽度或表单换行。预设保存/另存为/删除经管理菜单保持可达；设置与预览独立滚动，
  「加入队列/开始导出」由 setup page 固定底栏承载，避免小窗口滚动时主动作离屏。
- **按钮规格（同轮）**：`BUTTON_SIZES` 与字段高度分开；页面主 CTA 显式 `primary + large`。
  QSS 尺寸规则必须带与角色规则相同的 ID/属性限定，避免 legacy ID 覆盖单独 `[controlSize]`。
  accent 主动作的文字/图标共用 `text_on_accent`，包含工程卡和导出入口。
- **子进程纪律**：一切子进程必须经 `twobyteasr/system/processes.py`（`run_hidden_subprocess`/`popen_hidden_subprocess`，
  `CREATE_NO_WINDOW` + `.cmd/.bat` 经 `COMSPEC /d /s /c` 包装）；Studio 模块禁止直接 `subprocess.run/Popen`。


## 待学习（术语纠错候选）闭环（2026-09-18 IV）

- **阈值**：`glossary_learning.DEFAULT_THRESHOLD=1`——单次人工修正即在术语库"待学习"可见；schema v3
  候选按 `evidences`（token→元数据）计数，v2 计数迁移为 legacy 证据不膨胀。
- **来源隔离**：只有 `MutationOrigin.USER_EDIT/SEARCH_REPLACE` 进入学习（`LEARNABLE_TEXT_ORIGINS`）。
  `set_text` 对非人工 origin 推进基线——AI/SafeFix/导入文字永不冒充人工修改。查找替换（replace_next/
  replace_all/查找页应用预览）以 origin=SEARCH_REPLACE 直接记录 (needle→replacement) 对；regex、
  文本整理、AI 清理、术语标准化不学习。
- **撤销语义**：命令级 `learning_observer(command, undone)`。打字链 undo 时按 `after_text` 不成立的
  token 精确回退（`revert_evidence`），多链证据互不影响；redo 以同 token 幂等；autosave/重开工程经
  基线播种不重计。已确认（accepted）条目证据清零时**保留确认记录**。
- **接受目的地**：`_learning_destination` 只解析工程/Profile 的 glossary_ids，绝不落到侧栏当前选中的
  游戏；未绑定即提示（未归属）。接受后词库 origin 记为 "Studio 手动修改/手动查找替换（用户确认）"。

## 测试归属约定（拆分后）

- 测试里 patch 目标必须指向**拥有该属性的模块**（拆分后 studio_ui 不再持有全部符号）。
- PySide6 测试一律 `QT_QPA_PLATFORM=offscreen`；headed/像素验收走 `scripts/verify_*_headed*.py`
  （`verify_p25_3e_windows.py` 等带真实窗口 + 像素探针）。
- `tests/test_studio_ui.py` 存在顺序执行崩溃（GDI 句柄问题，见 `docs/KNOWN_ISSUES.md`），单文件运行通过。

2026-09-09补充：多条follower在同个事件循环到帧时，以2ms有界机会合并发布，后来的帧不推迟已排定render，避免V2同步绘制后V3再等12ms。每tick字幕快照hash只计算一次，不跨tick缓存可变嵌套字典。验收资源采集与生产播放线程分离，结束使用MainWindow既有异步close_ready协议，音频架构未改变。


### Web逐帧与暂停操作身份（2026-09-09补充）

安全HTML/CSS只缓存有界不可变字符串+section，最多128项；变化输入仍通过同一安全清理，不能缓存并共享可变DTO。WebFrame绑定worker、内容、配置和唯一PlaybackClock的seek代际；帧返回及Qt排队后均拒绝旧身份。同cue内容变更/seek重新进入以新身份绑定首帧；清场后的同身份迟到帧不重开。普通首帧和快速通道都记录绑定不可变context的真实mpv ACK，不能将可变最新context与通用visible事件拼成成功。

LIVE保留整个构图，物理viewport超过960×540等量面积时整体缩放，原始V1及精确导出规格不变。正常首帧实际解码图也进入readiness，导入暂停主题不再等待不存在的第二帧。页面播放从PlaybackClock读取当前presentation值，暂停同代际不因小幅观察校正反复截图。live_cancel只取消所属session的旧暂停请求，在await边界检查控制代际，不能抢断已发出的CDP截图；不取消其他页面或导出。

共享WAAPI驱动先等待ready并冻结全部动画，再直接捕获实际viewport；不重复设置背景emulation，不以旧screencast bitmap代替精确暂停图。新版捕图已与实际1440p60/180帧MOV对照，仍需每次最终包关键帧/操作验收。流播放超过三个60Hz帧未收到推送时从同一运动页面取真实像素，epoch时间下界/page/control守卫防回流。mmap槽在旧epoch也保留到ACK或controller停止，不能因seek而提前覆盖在途像素。

时间轴统计区分静态内容、局部timing重绘、实际envelope访问与tile缓存累计；LOD桶数不等于多边形顶点数。指针合并/松手丢弃待发请求不等于中断libav正在执行的seek。诊断seek settlement使用单一可重置代际timer，无变化的compositor几何不重复setGeometry。


#### 2026-09-09 Web当前帧身份与取消边界

首次normal overlay与fast发布均保存包含worker/content/configuration/PlaybackClock seek generation的不可变native ACK；同cue重入可重绑，旧代际不能复活已清层。Web mmap槽仍须等ACK后复用。页面内取消只在await边界生效，不抢断已发CDP请求；暂停相同代际的小幅Clock观察校正不重截图。50ms无推帧后可对同一当前页面实际捕图，需在返回和Qt交付时双重核验身份；不以缓存位图伪造新帧。LIVE整构图像素预算与导出原分辨率独立。时间轴诊断使用单一代际trace timer，几何相同不重设；这些实现不意味着所有性能门已通过，当前失败见收口交接。
# Web字幕placement（2026-09-10）

2026-09-12边界补充：PlaybackClock保留mpv事件的单调接收时间，以同一观察恢复有理数视频帧采样；cue仍按半开区间选择，不延长旧cue。后台CaptionPixelCache预取真实首帧并打包透明裁切BGRA，mpv actor在边界发布同代际cue/raster/geometry，ACK持有文件寿命；换工程/关闭撤销缓存。缓存上限32MiB，重复内容共享像素、身份仍逐cue核验。ASS不以厘秒四舍五入吞掉1ms真实间隙，非整厘秒边界用有限alpha envelope。

已准备的、不重叠 source 区间可由现有 mpv 观察线程直接投递首帧，八项上限；同次提交固定一个帧样本，旧 GUI 发布/删除校验 cue 身份，重复 PNG 只更新存活时间。[ADR-0032](../adr/0032-caption-boundary-observation-publisher.md)记录所有权和实测限制：native 1000 条零失败，高级压力段仍有外部 IPC 跨刷新导致的首帧旧 cue，不能宣称全部零错帧。

文本显示补充：ResolvedCaptionStyle在字体加载后按安全宽度软换行，保存的cue原文/字号/时间不变，显式换行保留；Qt/ASS/Remotion使用同一显示文本。HTML以已加载字体和作者明确文本区域完成一次稳定排版，忽略临时收缩宽度，播放tick不重新测量。默认不透明正文先描边后填充，避免Cubic11细笔画被居中描边覆盖；作者显式paint-order/透明填充仍保留。

2026-09-16定高文本区域补充：仅HTML作者明确height或绝对top+bottom限定的区域，长句换行仍超高时，字体屏障中一次性搜索可容纳的显示字号，按比例适配字距/描边并保留原行高比例；auto-height仍保留作者字号，替换短句重新取作者字号。保存数据不变，不改构图/动作或在播放中缩放。超出最低可读字号仍放不下则caption_layout.overflow并拒绝验证，不能靠部分可见像素通过。详见[ADR0040](../adr/0040-bounded-authored-text-well.md)。

cue.transform.web_placement是可选归一化位置；旧position_x/y按PlayRes只读兼容。VisualCueSnapshot.layout.webPlacement传到LIVE configure/live_text与Remotion WebThemeCue，HTML档案亦用同一webThemeClock.js。宿主subtitle-placement与作者theme-motion/wt-cue分层，位置变更不再被播放时丢弃。见[ADR-0018](../adr/0018-web-subtitle-placement.md)；真实Studio/成片门进度以当前活计划为准。

## 独立预览合成与filmstrip（2026-09-10）
播放时video_composition_worker持有最新轨道帧与GUI生成的不可变布局，在后台QImage合成后进入原生发布单槽。暂停、选框及布局仍归GUI；导出路径不变，见[ADR-0019](../adr/0019-preview-frame-composition.md)。

时间轴FilmstripCache接收由实际像素格计算的FilmstripView；paint仅消费缓存，不能按V1绘制顺序抢占队列。每个可见clip先首/中/尾代表格，按clip轮询，再填其他可见格，最后左右各半屏预取；播放头移动只改变优先距离，pan/zoom更新generation，旧结果不进入新视口。32MB QPixmap内存LRU与filmstrip-v2磁盘JPEG，键包含媒体路径/mtime/size、源秒、128×72及sRGB版本。独立低优先级线程持有最多4个PyAV容器，近关键帧先显示，每张结果先交GUI再压缩存盘；5秒无交互且CPU空闲才逐格精修，10秒后才懒生成秒级缓存。播放暂停全部解码；seek/拖动/滚轮延后空闲层。sidecar记录实际PTS及是否精修；前台不等待精修或整段秒级缓存。clip源入出点与timeline跨度共同映射，QPixmap仅GUI创建，所有媒体解码和图片压缩均在独立后台。

## 字幕设计V2（2026-09-10）

2026-09-16当前生成路径补充：source-5按用户要求优先完整6秒动态图形，三方向均保留作者MotionSpec；旧静态选稿描述是历史流程。卡片提供代表帧、明确标识的细节放大和实际全画幅144帧/24fps视频（窗口12fps循环），全程透明则失败。整体重做方向是一次新创作，精确技术修复仅开放诊断路径。Responses SSE单次请求分别限制协议32MiB、正文1Mi字符，必须完整终态才能算生成成功。用户显式继续草稿时可严格恢复“两份完整候选+第三份完整设计元数据”的截断前缀，仅通过原模型补缺失源码字段；原失败和部分正文的身份/哈希保留，不虚构完整响应。只读兼容旧Windows换行展开哈希，恢复收据重新绑定真实文件字节。宿主--wt-u在1080p为12px，作者参考像素必须声明局部100vh/1080单位；不改变已有主题的单位契约。时间/节点所有权统一规则见[ADR0039](../adr/0039-motion-property-time-ownership.md)。
ArtDirectionSpec→三份DESIGN先落盘→模型分别编写三个静态英雄帧→用户选择→只为所选稿编写MotionSpec→真实浏览器像素/几何与逐项视觉证据→最多三次定向修复。新请求不再进入三个固定本地组件或分数选择。候选与brief独立落盘，已完成静态帧保留；失败后“重试静态英雄帧”补齐缺失方向，不要求先选择未完成稿。CONCEPT_PREVIEW可取消，未选择不得写完整动画。已有主题格式兼容读取。

新主题动作由共享`webThemeMotion.js`编译为一条paused GSAP时间轴，Python MotionSpec门与DOM重叠门互补。Studio逐帧传PlaybackClock，HTML传显式seek，Remotion传frame/fps；共享字体字节与字体加载屏障。至少65%阅读区间、逆向seek、换DOM销毁与cue结束清除见[ADR-0020](../adr/0020-shared-theme-gsap-runtime.md)。旧CSS/WAAPI段落仅描述旧主题兼容实现。

Grok CLI采用仓库外补全cwd和禁止工具策略，避免把仓库开发指令带入主题生成。文本分节兼容标题同一行；工具请求/过程说明不作final。截图用ACP image块，压缩后严格限制Windows命令行长度，诊断日志隐藏提示词。阶段A只发送必要帧，失败渲染保存的像素亦可作为定向修复输入。

主题创作校验默认要求字幕位于下部；导出显式用户placement时按实际文字跨帧包围框取动效ROI，不再强制底部或只采下部条带。全画布可读性、透明度与有限入/出场动画门仍保留，避免用户移到中部后被导出校验误拒。

### 物件材质与动作归属（2026-09-11）

`caption_creative_pipeline`的source3记录以明确的主题声明、作者材质选择器和实际像素证据验证Balatro；不再要求每稿同时包含chips/mult/joker/foil/card-slider/crt六种视觉类。用户已授权三稿全部动画时直接进入动作制作；默认静态选稿流程不变。source版本分离新缓存，旧主题数据与读取兼容，见[ADR-0026补充](../adr/0026-authored-caption-source-and-pixel-ledger.md)。

作者源`author_balatro_material.py`分别拥有paper/mint/television构图和轨道，公共CSS只负责字体/语义布局。纸墨、金属、CRT纹理不跨物件套用。当前A用现有600ms上限的90–600ms完成印墨；B只用不重复的渐变反光与错时亮点；C在显式关机亮线接管时关闭玻璃层，防止压缩纹理残留及GPU历史差异。`webThemeMotion.js`/`webThemeClock.js`和Python MotionSpec协议本轮未改；所有消费者沿用同一暂停时间轴。

### 2026-09-12 回归边界

MainWindow延迟回调用QObject上下文绑定生命期；关闭页面后仍在libass工作的几何任务允许完成计算，但丢弃失去接收者的结果。StudioCueController持有选择事务，Page仅转发并由controller更新Web调整可见性；StudioProjectController的open_project_entry负责可见窗口Readiness，低层open_project仍独立以免递归。SubtitleProject.validate必须包含recipe校验，不能落在visible_cues的return后；无效recipe保存不能触碰原文件。候选卡的两/四列按钮与列表项高度共同依赖可用宽度及布局换行高度。
# 2026-09-20 时间轴识别与交付

识别结果工程以 `generation_metadata.timeline_recognition` 显式保存时间域与原工程快照。`projected_cues` 统一编辑/预览/导出转换；未改动的时间轴不重复切开跨切点字幕。返回完整录播及撤销保持原稿和结果两套状态。[ADR0043](../adr/0043-timeline-recognition-snapshot.md) 记录边界。

普通外部媒体拖放异步探测后由 `MediaDropCommand` 一次事务入轨，落点决定时间/轨道，旧锁轨避让、新轨未锁，整批单次撤销。完成页用任务结果快照导出，支持多选说话人（含未判定）、四种格式及合并/分人，保持时间和空白。字幕路径只在主动导出成功后显示。

跟随每次播放时钟 tick 滚动，手动滚动暂停跟随两秒，编辑拖动时不抢视口。字幕边界计时先将时间轴边界映射到源时钟，避免 1ms 定时器风暴。主轨多个片段共享 transport key 时仍更新片段实例身份。实测中位接近 16ms；冷代理切换及部分长帧仍存在，不能据定时器设置声称全程 60Hz。

变速主轨以 `MpvCanvas._source_rate_multiplier` 区分源时钟速率和 UI/audio 传输速率：mpv 与源时钟使用片段速率 × UI 倍速，公开传输速率仍为 UI 值，避免音频图再次乘片段速率。切点、空白及卸载时更新/复位乘数。真实 2倍片段、重复实例与空白跨越检查见 `timeline_delivery_audit`。

## 2026-09-20 静态字幕与词边界

`static_caption_contract.shared_static_recipe` 限定可共享的静态字形；`advanced_live_renderer` 的墨迹锚点成为其预览/导出共同布局，描边阴影留边不改位置。`static_caption_export` 缓存裁剪PNG，简单图直接接入 `export_filtergraph`，普通ASS路径保留。丰富fill胜过旧scalar，梯度轴按字形块投影且CSS转换角度。

`cue_word_alignment` 只读原token，按当前文本匹配后映射剪辑时间，保留多字token。自动断句用右词start；手动剃刀保留切点并提示首词间隔/缺证据回退，普通文本编辑不改时间。见ADR0046及本轮plan；音素真值不由模型时间/频谱冒充人工听辨。

2026-10-10（ADR 0101）：`cue_word_alignment.align_text_to_tokens` 是唯一匹配器：先找完全相同片段，否则字符对齐——删去的字不占单位，替换段沿用原 token 整段时间且不可切，听不到的新增文字与前后字合并，逐字原样少于一半（或少于两字）判为缺失；同一行重复/拉长的 FireRed token 不再整条放弃。文字被识别后处理改过的证据行只用 `acoustic_words`。独立字幕回执新增 `evidence_clock_offset_ms`（工程时间−证据时间，随移动/波纹/切分/合并维护）；改字后先对回执自身的实测字重新对齐，回执为空时按该偏移从证据重算；`studio_caption_timeline.recover_caption_words` 在打开工程时为旧回执补字（偏移取记录值、邻近字幕或 0，文字须在本字幕时间上对得上，写 `word_recovery`）。剃刀 `describe_split`：已开始发音的字归前段，切点前无字/后无新字返回 `SplitBlocked`；无字词时为显式估算。

同日深夜：剃刀块内大字改为整句居中、只移动字间分界标记（`timeline_razor.paint_split_text`）；时间轴字幕块与翻译块文字居中；合并工具改为 `timeline_merge.py` 的轨内虚线“合并后”块＋时间尺跨度＋表头格状态，动态层绘制、区域重画，取代 `_paint_tool_card`；合并邻居规则 `studio_timing.merge_neighbor_allowed`（跳过与锚点时间重叠的其他说话人字幕），时间轴拖动合并与 Shift+Q/W 共用。

字幕身份取 `PlaybackClock.media_frame_ms` 的实际观测帧，UI播放头仍可平滑推算。计时器预测的边界早于解码帧时，等待下一次媒体观测唤醒，不发布未来cue或以1ms计时器忙等。静态直接导出在fps=0时探测并继承源帧率，不能默认降为30fps。

### 2026-09-20 AI字幕设计分阶段产物
当前入口由 authored_generation 在既有候选WebTheme/MotionSpec契约上执行精简方向说明→逐稿实现→结构安全修复→真实试渲定向修复（每稿模型修复总计最多2次，试渲修复最多1次且占用同一总数）。阶段遵守传入总deadline；本轮源码试验显式1800秒，普通DeepSeek UI沿用reasoning策略将配置1800秒扩为3600秒并记录实际值。不因一稿失败丢弃已完成稿；先完成稿的完整动画可查看/选择。provider操作身份与所选版本验证/导出身份分离。ThemeLedger原件、组装结果、修复版本分开，原子落盘。saved_theme_tasks只恢复本地成果，继续才发新请求，不假装恢复远端请求。
authored_preview复用以原始需求、实际正文、源码、HTML、资源/字体字节、渲染器/检查器版本和预览文件哈希为依赖；变更则重渲。技术、运行和视觉质量分别记录；不执行语义审查也允许主动选用已验证预览，实际核心要求违背可明确阻断。普通建议及用户选择不伪造成系统质量通过。HTTP请求拒绝保留有界脱敏原因；agy两种结果封装均优先明确structured_output。
共享webThemeClock在字体屏障后以无动画的布局值测量一次，再还原动画并用显式局部时间采样，避免短句被墙钟时刻的出场字距污染。极短旧CSS整句降级不会创造字级ASR时间。实际字体诊断通过Chromium平台字体查询，元数据字体名本身不是命中证据。

`authored_repair`将非breathe轨道的正repeat准确定位到单字段，replacement_schema仅允许0；模型补丁仍需逐叶保持其他源码，并保留原失败版本。技术与实际渲染通过、只有非阻断主题建议时允许主动采用；选择记录不改写accepted=false的审美结果。最终935b15a的保存稿恢复/采用/重开/导出证据绑定同一源码70a68bd1…1a85a6，不能冒充最终新生成通过，详见2026-09-20-ai-design-reliable-delivery活动计划。

## 2026-09-20 · 文字主导美术改版

Authored方向沿用六字段，移除自动继承历史单件容器要求；产品skills与请求SHA共同留痕。`data-emphasis`经共享webThemeClock在字体屏障前匹配实际正文，内容不变，换句不匹配时不生成重点；LIVE/档案/Remotion共用。美术改版允许HTML与排字协同变化，技术微调边界保留；明确用户锁及相对生成快照的手工差异由theme_revision_constraints保护。修订应用保留cue外观覆盖和宿主时序/Transform。关键帧先落盘并可选同模型图审，再渲完整动画；图审建议不作采用硬门。详见[ADR0048](../adr/0048-content-bound-emphasis-and-art-revision.md)。

作用范围传入方向说明的画面位置比例及局部坐标。材质检查识别宿主的条件文字层和静态SVG标签链，动作仍只依赖常驻class。选择器不存在时，定点修复的最终请求保留已有节点清单。单候选槽由请求拥有，新主题id保留在源码；不能用回复覆盖另一个现有候选。元数据语法破损仅在完整源码可独立解析时有一次局部修复，源码保持；原件/规范化副本各自哈希留证，继续读取两者均校验。

真实试渲修复请求只发送当前单稿、实际失败证据和文字/范围上下文，避免重复方向提示使预算预检拒绝。视觉审核记录要求真实文件哈希、具名读图和具体意见；评分仅为可选历史证据，不作为通过或采用门槛。审美accepted与技术/核心要求blocking分开。


## 2026-09-21 · 主题框体与认可动作保护

本节覆盖前一节“文字主导”的冲突默认方向：生成、六段说明、产品设计技能、增强、整稿重做、图审和修复默认保留实际承托的主题框体与角色，阅读期允许局部材质和角色细节；用户明确要求无框才例外。面积、去框、开放排字和持续动作减少都不是美术评分。历史选用记录不自动注入为满意样例。

`theme_design_preservation` 在默认材质增强中合并用户锁与原HTML/MotionSpec保护，在恢复保护字段后验证；CSS布局/可见性不能被材质改稿偷偷重写，颜色、字体、阴影、描边、表面可修改。明确整稿重做仍允许相关构图协同调整，继承框/角色/认可动作保护提示及手工差异锁。存量 authored 主题保留原结构时不强加后来引入的CONCEPT类名门，资源、安全、动画与阶段不透明度仍校验。仅当前字体/字号的显式变量引用可恢复原值；字体声明不允许递归CSS变量，分节fontWeight不再丢失。原始响应、规范化/受保护副本、来源哈希分别记录。

动作退步来源是逐件作品整稿改版删掉承载节点及breathe轨道；没有证据指向公共时钟退步，未回滚相位映射。旧稿、否定稿和局部美术增补保留独立来源，不能把人工增补记作模型首次生成。

### 2026-09-21 字面精修与主体边界证据

`caption_material_direction`与打包design-skills 20260921.2将文字表面材质、主体完整进出、板内留白和低频持续细节列为独立创作/审查目标。材质增强继续冻结HTML/动作/几何，允许text-clipped背景（含-webkit-background-clip）；明确动作问题走已有“修复动画”或声明保护项的重做范围，不将旧缺陷当成认可动作冻结。旧版本/用户锁机制不变。

`authored_motion_review.capture_motion_review`通过生产HTML和唯一GSAP时钟，采集6秒及1.5秒各15帧，生成统一裁切尺度的entry/hold/exit三表。`review_frame_paths`同供应商及agy共用，最多三表+game/detail，旧proof至少含exit/end；不再遗漏退场。预览v4及依赖哈希使旧缓存失效。离散帧只提供对象/边界/材质线索，完整正常速度动画和真实成片仍是节奏验收依据；图审为非阻塞意见，不能替代用户认可。

## 2026-09-23 工作流修复

媒体加载以真实 file-loaded/path 屏障绑定当前工程最新 ASS，同工程代理换绑保留字幕意图。V2 晋升原生播放层后，compositor 按实际 track/clip/source 三元组去掉重复 secondary 解码。工程库后台 QImage 有界缓存按文件版本失效；旧解码不能覆盖新自定义封面。DesignTarget 冻结投影 cue 与会话，渲染副本使用 timeline 域，原工程仍保存 canonical 数据；成功应用后的重试接受自身样式后状态。具体约定见 [ADR0056](../adr/0056-workflow-selection-and-source-evidence.md)。

## 2026-09-24 保存失败稿、核心词库与选择范围

自含 SVG 的 `feMerge/feMergeNode` 与 `feTurbulence seed` 在契约、HTML检查和渲染白名单一致；seed只允许该节点上的0–4096整数，外部访问门未放开。局部补丁的相对叶子路径只有在候选索引明确、展开后恰为允许路径时才接受，其他候选与原始响应不变。真实 `render_validation` 可携带短错误和有限几何数据做CSS/动作定点修复；浏览器启动/超时类失败仍只重试必要渲染。源码、文案、目标、资源指纹继续决定产物有效性，选择卡片不会改工程。阶段成功文案说明“此步骤完成”，不冒充已应用。

完整建库的检查点配置版本5兼容读4；旧整页标题抓取的完成标记需重新枚举，但已取得词条保留。MediaWiki游标保存当前分页、待访问子分类与已访问集合；API错误不消费游标或冒充完成。可靠角色目录先落核心候选，再从已发现角色页的技能容器提取技能名；装备只提取结构化名单，导航标题不新增为实体。HTTP失败更新域健康/冷却；每页及时存储，预算用尽或取消可继续。真实性证据、实体用途和覆盖状态分别记录，目录核验不能冒充逐页正文核验。

预览默认勾选需要核心/推荐用途、明确非“其他”等分类以及目录/页面证据；装备等扩展仍可搜索和人工选择。无法测量真实频率时保留规则推断说明，不能用来源站点代替频次。采用保留来源、验证类型、分类、优先级和原任务身份，显示“AI检索（用户确认）”；已有人工记录和用户词库不迁移。

候选选择以规范化词条身份保存，分类、变化类型或证据升级不改变身份。当前详情、高亮多选和勾选集合独立；普通行/复选框由一条业务路径翻转，Ctrl/Shift只建范围，Space统一设置。筛选批量操作覆盖全部匹配行、保留筛选外勾选，全局清空及仅选全部核心推荐明示范围。同一任务续跑保存显式选与不选，新任务不复用旧选择。增量证据upsert保留选择，部分写失败项保留可重试。详见[本轮计划](../exec-plans/active/2026-09-24-workflow-audio-design-glossary.md)。

本轮没有改音频输出实现：StudioAudioEngine使用原媒体连续FFmpeg变速、PCM混音与QAudioSink，原生mpv视频音频关闭。V显隐与A静音是不同状态，验证单轨时必须同时记录音频贡献者。新增审计仅在隔离验收入口启用，捕获设备提交前PCM，不录系统声音，不等于真人听音。


## 2026-09-24 原生CLI终态与未验收提案

Grok原生JSON Schema请求以CLI result回执作为终态；assistant/message_stop仅为候选正文，不触发提前结束。失败result不与空正文比较、不发成功final；schema重试耗尽显示字段实长/上限，避免整段HTML回显。无result结束按协议失败，真实冲突终态继续拒绝。只有明确schema失败且完整合法JSON、当前Schema确有违规时，才将哈希绑定正文记作completed=False提案；已有受限叶子修复必须取得新的响应并通过全部技术/渲染门，才能产生可用候选，不改变两次修复和总时限。取消/超时回执绑定当前handle，未知用量不复用上一请求账单；内容Schema失败不触发供应商熔断。


### 2026-09-25 紧凑实现与抽象表面能力
`authored_prompt`按当前单稿语义字段选择；宿主清单/历史诊断/重复业务契约不发送。原要求与锁不截断，记录前后分块，最终仍走供应商统一预算门。重做也消费`2BYTE-ARTWORK/1`而非巨型候选JSON。`caption-components-2`提供独立几何/材质/边界/字面/动作轴，展开为普通安全源码+MotionSpec2，v1继续兼容，自由安全源码保持开放。源文件、当前预览指纹及请求归属校验共同允许独立采用，审美建议不做技术门禁。旧未实现方向继续时明示抽象策略调整，历史已采用作品不改。

r4短接口仍必须保留宿主为全幅坐标、作者静态布局显式定位，以及MotionSpec start/end为各phase内部比例；6000ms/resolve400/start0/end0.8是5600..5920ms。不能通过修改旧主题的比例解释修复新提示问题；旧原件按原语义回放。


## 2026-09-26 候选工作台、恢复回执与源像素动作

`CandidateAttempt` 将 job/candidate/attempt/输入源码SHA分开。候选动作先记录 accepted/rejected 与原因，再提交 worker；本地检查、远端传输、正文分节和渲染各自记录。`PublicProgress` 的进程心跳只更新本地状态；HTTP接收/CLI stdout与正文更新时间独立，没有供应商证据的百分比、排队或思考保持未知。CLI字节是解码行测量，不能冒称token用量。正文检查点在节流周期保存原文、分节边界和摘要。

主操作按产物选择采用、补全、源码修复或零模型预览重建。历史失败次数不永久锁住显式重试；每次补全/技术修复最多一次供应商调用，取消/失败保留原稿。带 operation 的完成信号丢弃取消或过期响应；实际预览、指纹和当前目标验证之后才能更新并采用该候选。RIG的本地origin搬移仅处理完全相同、无歧义无冲突的常量，严格MotionSpec验证仍保留，原响应不改。装饰性同文本同字体副本共享正文换行几何，原有偏移和颜色保持。

候选工作台针对2–4稿使用顶部横向胶片条、中央唯一大预览与轻量设计/动效/记录/源码标签、底部固定主动作；高级操作进入菜单。默认状态降为就绪/本地预览/源已保存等一行摘要，完整本地/传输/正文/制作证据仍在生成记录。更新保持选中项和列表位置。GIF片段定位读取实际逐帧时长，不能从帧号猜固定fps。状态与失败原因不再埋在可滚动按钮墙下。

MotionSpec2扩展有限 `pixels` 能力，build/resolve的`--pixel-progress:0→1`由原共享GSAP求值。浏览器SourceGraphic的真实字框RGBA经稳定空间分组、掩模、位移和透明度计算，不复制字幕文本、不创建第二时钟。Noita组件v9完全复用v8 HTML/CSS/appearance，仅替换进退场；炼金像素簇/矿物源图格块/符印锚点收放是三种规则。阅读态撤滤镜并恢复原裁剪边界；短cue沿用统一稳定策略。编辑源仍为普通WebTheme HTML/JSON，现有PNG代理与导出消费同一源时钟，运行时改变使缓存失效。新pixels轨须本版运行时，导出HTML内嵌该运行时。契约、性能与研究边界见[ADR0068](../adr/0068-source-pixel-motion-and-candidate-attempts.md)。

v9短片尾帧约束同时覆盖24fps电影与30fps代理：1.5秒共享resolve窗口仍为100ms，像素轨end=.52、附属轨至多.55，法印最后清空；不修改旧主题时钟或静态外观。供应商组件原响应/原展开保留，本地重编译另存父源哈希与逐路径差异，再经实际渲染和档案往返验证，不能给原响应追记衍生版成功。


### Noita 可读分层动作与24fps候选播放

v10保持v8静态源，MotionSpec2可选readable-pixel策略按>3s/1.8–3s/<1.8s分档，默认560/460、320/280、最多110/110ms；≤260ms稳定阅读。panel/text/ornament轨分开现有RGBA，临时panel绘制层不复制正文且卸载还原顺序。退出末尾45ms清空；旧v9策略不变。正文47%入口前归位，后半段完成原图标与点缀。稳定源保持，原呼吸细节相位跟随新入口起点。

CandidatePreviewPlayer只消费已有透明PNG，按实际24fps媒体位置播放，最多12张QPixmap缓存；单一主预览与放大共用。深/浅/棋盘背景仅为观看，视频叠加保持原媒体背景；旧GIF仍兼容，不能用压缩后GIF帧号猜时刻。验证与保护边界见[ADR0069](../adr/0069-readable-source-pixel-timing.md)。

## 2026-10-01：Razor字幕归属与连续映射

在修改媒体几何之前，studio_clip_edit._working_copy 仅对同源、四个整数端点完全相同且唯一匹配的V1 clip与旧sequence segment记录ancestry alias；解决旧工程独立生成clip ID导致右子片段不能关联captured recognition的问题。此关系使用现有segment_lineage，原cue/字证据/数据schema保持。

字幕视图将同族、源/时间轴都连续且所有接缝按联合仿射公式精确round到同一源整数ms的razor子段合并，媒体片段仍独立。剪切从此联合映射计算源切点，避免对子段再次舍入；V1/V2共用，重复源实例不能合并。Q/W按删除区间投影，原cue不被改写；短投影不再因40ms门槛被丢弃。

## 2026-10-03 术语完整建库与可审阅终态

主入口固定为无菜单的“AI 完整建库”，由 `glossary_fullflow` 内部完成来源/有效缓存/实际模型处理/补充查询/合并/筛选，不以解析目录0词跳过模型。来源请求与原生模型搜索能力分列；来源主题需全称/实际别名匹配，补查category限已知类，正文再次核对主题。缓存保留来源时间，仅有效且相关的资料可复用。模型无证据建议保持none/未核实；确认写法与稳定库ID优先，后批不得丢首批或降低证据。

规划查询、发现链接、fetch、parse、verified、AI原始/唯一/重复/新增/过滤分别计数。逐行过滤原因与模型批次写检查点/事件；尝试、真实发送、成功返回独立，发送前拒绝不能记成调用成功。预览统计“待审阅变化”和“整理名称”分开，零勾选/零差异禁用应用；失败/部分完成/无变化不声称完整游戏覆盖。运行状态只来自实际阶段、活动和取消/终态，迟到任务不得覆盖另一个库。


## 2026-10-04 独立字幕工程时间与统一波纹事务

生产工程在模型、会话 cue lookup 和渲染 revision 建立之前，由 `studio_caption_timeline.ensure_independent_captions` 将旧工程当前实际可见投影固化到 `project.cues`，并持久化 `render_settings['_cue_domain']='timeline'`。已有时间域标记的工程直接使用这些对象，保存重开不再次投影。cue ID、speaker_id 对应的字幕轨、文本、样式和人工编辑保持；字幕无新的宿主视频轨，V1 锁定和输出禁用不决定字幕编辑权限。旧 Razor 联合仿射映射仍用于迁移前的可见位置和媒体几何，迁移后 Q/W 不再以 V1 时间重建字幕。

新增 `studio_state['caption_timeline']` version 1 保存完整 `source_archive`（原 cue 全部字段）及按稳定 cue ID 索引的 `instances`。每个实例保留 source_cue_id、原片 source_start_ms/source_end_ms/source_path、evidence_refs 和已验证字词映射；原 ASR evidence 不改。words 使用工程时间，word_base_interval/word_base_words 保留手动纯平移及撤销所需基准。边界缺少完整字词映射时保留一次完整文本，记 needs_review 并进入已有 issue 检查状态；不按字符比例猜裁切，也不复制完整句子到两侧。

`studio_clip_edit.ripple_ranges_command` 对合并后的半开范围从后向前应用；Q/W 从有效可编辑目标视频片段解析一个范围，同一范围应用于参与的未锁视频、关联音频和字幕，每次仅一个编辑事务。普通 Delete 保留独立字幕。字幕默认跟随，自己的 `locked_speakers` 或 `caption_ripple_disabled_speakers` 才能跳过，并显示简短状态；输出隐藏不构成编辑锁。ClipEditCommand 的快照包括媒体图、字幕、时间域与修改过的 studio_state 数据，undo/redo 和 autosave 同步恢复；关联 A 按 clip 实例同步几何，转场 reconciliation 在 finalization 后处理悬空与新接缝。

独立字幕预览使用现有 CaptionScene 的工程时钟单一 bitmap 前景，包括冷打开的第一条普通字幕。原生 ASS 事件不承载独立字幕，因为 mpv 当前源时钟不能唯一表示同源多实例或被关闭的 V1；失败恢复也不退回该源时钟。字幕导出直接消费规范工程时间，与保存和重开保持一致。源码正常入口r4、最终冻结与实际根入口同场景各36项通过：真实Q/W、linkedA2、完整undo/redo、重复数字、自身锁提示、冷首单句、SRT和洛克103cue副本迁移保持；provider0、source archive/原ASR/身份/SHA不变。详见[本轮交付](../../releases/local-studio-workflow-20261004/README.zh-CN.md)。


## 2026-10-04 持久多选、A 工具与保存式转场

`studio_selection.ClipSelection` 同时记录视频、实际音频 clip 实例和独立字幕 cue 的稳定 ID 集合。框选期间与松开后使用同一几何命中结果，实体边界采用实色描边与半透明填充；窄对象高亮有效宽度至少 2 个逻辑像素，不扩大实际时间命中范围。A 工具按当前对象起点/空白点击位置选择跨越该时刻及其右侧全部未锁定对象，包括离屏项；Shift 只选当前轨。输出隐藏、静音不等于编辑锁；链接 AV 移动/取消选择是同一可编辑单元，拖动开始时同步显示需要移动的关联对象。跨轨组移动保留同一个 delta，沿用碰撞、时间下界和 ClipEditCommand 单事务撤销；不会对每个成员另开一次波纹剪切。工程切换清除临时选择，不改识别或工程 schema。

`studio_state['clip_transitions']` 保存列表，每项有 `id/media/track_id/left_clip_id/right_clip_id/edge/duration_ms/start_ms/end_ms/type`，音频另留关联 video ID 以便 Razor 后重连。媒体分为 video/audio，edge 为 seam/in/out；重复应用同一接缝更新原 ID，删除只删该对象。`default_video_transition_ms/default_audio_transition_ms` 为已有 studio_state 中的可保存设置，默认 500/300ms。接缝只接受同轨相邻片段，时长受两端片段及源素材 handles 约束；余量不足明确提示改用片段首尾淡入/淡出，不移动下游片段或字幕。片段 split/move/delete/Q/W 后在统一 finalization 内 reconcile 端点后代、重新计算范围并移除悬空引用。

`studio_transitions.transition_windows` 的权威索引为 `(track_id, clip_id)`，仅全媒体图唯一 ID 才提供旧 clip_id alias；输出几何临时扩展素材 handles，工程片段边界不被修改。预览 active layers 和视频 export 同按工程时间调用 `transition_gain`，与已有 opacity 相乘。交叉溶解将 outgoing 保持为 SourceOver 底层、incoming 线性渐入；单端淡出/淡入使用同曲线，转场时原生底层加入 raster composition。带视频转场的输出禁止 direct passthrough，实际导出由生产 compositor 渲染；无转场普通重叠仍保留旧 topmost clip 规则。音频 equal-power 两侧逐样本 sin/cos 包络由 audio graph 共用同窗口，遵守实际 contributor 路由。

A、Ctrl+D、Ctrl+Shift+D 进入现有快捷键设置。已明确清空的绑定保持清空；新默认与旧用户自定义键冲突时保留旧绑定，新命令待改绑并提示。编辑器、搜索和 IME preedit 不分发时间轴命令。工具栏按编辑/播放/视图三个组的真实 sizeHint 换行，保留完整时间码、速度、声音诊断和视图控件命中区域。

正常source最终r7、冻结自然/放大、提升后实际根入口各43项通过。DPR1.75/3.0625真实工具条0相交，窄cue高亮2px，A含离屏，Esc从实际eventFilter先取消手势并恢复资源；搜索/IME保护与改绑冲突有回归。实际mpv视频中点127/0/127、生产8秒MP4七点解码及equal-power38400音频采样最大误差0，保存重开一致。补充103cue洛克副本同SHA源码正常窗口17项、全/局部选中79/19与表格一致及滚动缩放保持；全input-to-paint p95/max26.82/41.74ms、局部20.42/74.78ms，raw interval含截图/等待，不称任意大工程FPS。实际根+GUI各OSexit0，[操作与成片证据](../../releases/local-studio-workflow-20261004/README.zh-CN.md)。
# 2026-10-06 当前词库差异与预览自身导航

完成页及文本工具生成当前词库预览前处理未提交草稿；从选中稳定库ID重新读取当前已提交 revision/digest、明确来源的场景，复用当前cue时间域的旧ASR，创建独立文字任务。已确认昵称由本地规范化独立落实，AI返回与回退另记账，不把本地差异称为模型修改。应用前继续检查工程对象、修订、正文/时间/身份/媒体以及词库 digest；等待期间改字、位置、关键帧、时间、样式或改库均拒绝旧预览。选择差异经一次 `BatchReplaceTextCommand` 支持 undo/redo，最终正文、派生词映射、保存与导出同源，原发音span不冒充新的英文声学对齐。

差异列表自身点击导航原会产生 select_cue 修订、误使有效预览过期。现在只允许该对话框拥有的导航重绑：先前绑定有效、同一工程对象、期间仅 select_cue 事务，完整可编辑文档哈希保持。哈希覆盖样式、人工位置/关键帧、媒体、正文、时间与身份，只排除已知视图书签、QC缓存和更新时间；不扩大全局修订保护的例外。源码正常入口 `glossary-apply-source-r5` 已实测第三人工样本预览/应用/一次撤销重做/保存/四格式导出；它是人工输入样本，不能当作该名字在原视频中的识别。该人工样本与下段真实新识别/复核范围分列。见 [本轮计划](../exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)。

授权后真实正常Home三本地模型完成，6处名称规范化进入同一exactref、57cue的Studio和四格式。原冷Home云端校对因可选疑似跨度触发整批repair后超时，50处理记录全部fallback，断句受预算阻断而本地降级；原报告与整体失败保留，不因后续文字复核或导出改写。当前词库AI预览按未锁定的最终cue构造请求；实际范围是57cue、50份segment:N原ASR证据，不是50原处理记录或三模型重跑。

（2026-10-10 起：下段“固定120秒”已改为每批一个请求窗口，仍在任务开始时一次算定并由拆分/重试共用；请求准备不再逐条重建。见[计划](../exec-plans/active/2026-10-10-polish-total-timeout-root-cause.md)。以下为 10 月 6 日 r4 的记录。）普通Studio当前词库文字复核使用固定120秒共享预算，在本地场景、别名和请求准备之前起算；没有正常UI可调等待选项。r4首个真实请求在本地准备已用10.218秒后获得约109.8秒余量，最终total_timeout、完整回答与成功终态均未收到，57cue全部回退。这不是固定扣10秒清理、idle超时或可选schema错误；修改外层审计等待或视觉创作的ai_design_*设置不延长该文字预算。见[实际超时分析](../../tmp/completion-glossary-context-20261006/recheck-r4-timeout-readonly-analysis.json)。

r4第二次正常Studio文字复核使用UI保存/启用的r57词库、Grok4.7官方CLI和v13协议，一次实际请求完成57cue、0fallback、无JSON repair；没有新ASR、断句或联网核验。仍有9cue待审、2处stu→Stew建议因缺独立本地支持被保护器拒绝、AI采纳0，不能称全部质量通过或准确率提升。云端与可见Save按钮保存副本两个阶段通过；原审计整体passed=false仅发生于后续尝试点击当前隐藏的导出目录按钮，未提交导出。分阶段结论与原失败分别保留，见[真实复核分阶段签收](../../tmp/completion-glossary-context-20261006/recheck-r4-r2-phase-signoff.json)。

零建议是有效预览结果，无差异可应用；回执仅留在dialog，普通Save不会自动写glossary_review_jobs，验收也没有注入generation_metadata或重盖旧recognition状态。有勾选差异并应用时才通过BatchReplaceTextCommand写入回执。此次普通保存保持全部57cue正文、时间、身份、已有words和50份ASR证据，只有副本序列化/UI状态可变化；见[逐cue连续性](../../tmp/completion-glossary-context-20261006/real-v13-review-caption-continuity.json)。历史完成页没有恢复原RunOptions，不显示原任务失败重试按钮；这些边界不因验收脚本变成产品能力。

后续同一完整r4包的独立delivery-only正常入口117检查通过、provider0，覆盖原真实57cue/exactref、四格式各57条、15–28秒范围的13秒1920×1080/60fps生产MP4，以及保存和人工位置保护；见[独立交付结果](../../tmp/completion-glossary-context-20261006/partial-home-delivery-frozen-r4/result.json)。它证明该保存正文的交付链，不把第二次复核的隐藏导出控件失败改成整体通过，也不重跑或修复原冷Home的云端断句。

## 2026-10-17 视频转场效果（推移模糊、甩镜、缩放模糊、闪白、色散故障、拉伸）

白话：同轨两个片段之间的接缝，除了原来的交叉溶解，还能选六种效果；预览（暂停、拖动、播放）和成片用同一份代码画，画面一致。片段首尾仍是淡入淡出，音频仍是恒定功率交叉淡化。决定与兼容约定见 [ADR 0130](../adr/0130-video-transition-looks-shared-painter-and-look-field.md)。

**数据**：视频接缝记录可选 `look: {id, direction?, intensity}`（`intensity` 0.5–1.5；方向：推移/甩镜 `left/right/up/down` 表示画面移动方向，闪白 `white/black`，拉伸 `horizontal/vertical`），`type` 仍是 `cross_dissolve`；交叉溶解不存 `look`。`studio_state['default_video_transition_look']` 是「应用默认转场」（Ctrl+D、工具栏菜单）用的效果。`normalize_look` 是唯一的校验入口：不认识的 id 读作 None（按溶解播放），`set_transition` 不传 `look` 时保留已有值（包括不认识的），所以改时长不会丢效果。`reconcile_transitions` 本来就用 `dict(item, …)` 保留未知字段，剪切/移动后 `look` 跟着后代片段走。

**取样**：`transition_windows` 对带 `look` 的接缝给两侧各一个 `curve='look'` 的包络（前段 `out`、后段 `in`，不再有溶解的 `hold`）。`transition_effect(envelopes, t)` 返回 `IDENTITY_FX` 同结构的字典：`opacity`、`dx/dy`（画面宽高的比例）、`sx/sy`（以层中心缩放）、`blur_x/blur_y`（方向模糊长度，画面比例）、`zoom_blur`、`rgb_split`、`glitch` + `seed`、`tint` + `tint_alpha`。推移与甩镜两段一起移动一个画面（三次 / 五次缓动），模糊长度跟速度成正比；缩放模糊与拉伸在接缝前加速放大、之后从放大收回，中点前后约 6% 时长短暂叠化；闪白与色散在中点直接切换，被全白 / 故障盖住。所有效果在前段开始、后段结束时都是恒等，转场窗口外不改变任何层。`transition_gain` 现在等于 `transition_effect(...)['opacity']`，对旧包络结果不变。`transition_fx_active(fx)` 判断除透明度外是否有变化。

**画法**：`playback/transition_looks.paint_with_effects(painter, size, image, local, matrix, fx, opacity=, mode=)` 是唯一的 Qt 画法。只有位移 / 缩放时直接画；有模糊或着色时先把层按画布原尺寸画进透明缓冲，再用面积平均（`QImage.scaled` 平滑缩放 = 盒式滤波；绘制时直接缩小是双线性采样，画面移动会闪）缩小：方向模糊沿运动方向“每 3 个画布像素一个缓冲像素”，缩放模糊两个方向按拖影长度缩小（最多 4 倍）；短于 2 像素的拖影不画。再在缓冲上叠画（方向模糊最多 4 份，缩放模糊最多 32 份，间距约一个缓冲像素），超过 4 份时用 16 位缓冲按 1/n 精确平均（不能用画笔透明度：只有 8 位，且 Qt 的 Plus 先截断再乘透明度），4 份以内 8 位已准确；着色用 SourceAtop 只染该层，最后放大画回画布并沿用层透明度与混合模式。色散与横条错位在源图上用 numpy 处理，横条种子是“转场 ID + 每 40 ms 一档的工程时间”，所以暂停、拖动、导出同一时刻画法相同。

**三处调用**：`studio_video_flow._multitrack_preview_layers` 每个播放头刻度取样，层上带 `transition_fx`（无效果时为 None）；`VideoCompositionScene._render_composition`（暂停 / 拖动）与 `VideoCompositionWorker`（播放，`transition_fx` 进签名，有效果时不走 GPU 直通）在 `transition_fx` 非空时改用 `paint_with_effects`；`video_export.compose_video` 每帧用同一取样，`paint_layer(..., fx)`。转场期间两段都由合成器解码叠画，沿用原来 `transition_active` → `_composes_base` 的规则。导出路线不变：有视频转场就逐帧合成。

**界面**：视频工具页「转场」框（`studio_transition_ui.create_inspector`）在视频接缝上显示七张效果卡片（卡片画面由 `transition_looks.sample_frames` + `compose_pair` 用同一画法生成，悬停或选中时循环播放；名称在图片下方单独一行）、方向按钮（只显示该效果可用的方向）、强度滑杆（停下 250 ms 后提交）、类型、作用端、时长、「设为默认」、「删除转场」。换效果时保留仍然适用的方向和强度。卡片、方向、强度、时长各是一步撤销；撤销 / 重做后面板通过 `undo_stack.indexChanged` → `refresh_properties` 跟着刷新，不切换工具页。默认值区（折叠）多了「视频效果」下拉框，标题显示当前默认效果。时间轴工具栏「转场」→「视频」多了「应用转场效果」子菜单。时间轴上的转场框挪到片段行底部（片段名称在顶部，后一段的名称正好从接缝开始），带效果的接缝框里画一个小图形（箭头 / 双箭头 / 圆环 / 实心圆 / 错位横线），交叉溶解仍是叉。

**检查**：`tests/test_video_transition_looks.py`（14 项，含 FFmpeg 实际导出推移 / 闪白 / 溶解的接缝帧）；真实窗口 `scripts/verify_video_transition_looks_headed.py --output tmp/<新目录> [--theme warm] [--no-export]`（私有桌面、隔离数据、生成的红 / 蓝素材）：Ctrl+D、点卡片、方向、强度、撤销重做、七种效果三个时刻的预览画面、mpv 实际画面、默认效果、播放经过接缝的合成耗时、保存重开、窄窗口、卡片名称不与图片重叠，以及每种效果预览与生产导出同一时刻的画面对照。没做：单帧“保存当前帧”不画转场（交叉溶解也一样，此前就有）；macOS；打包版。
