<!-- daily-vm2-cover-studio-recognition-20261127:start -->
2026-11-27。工作台辨識會回報時間戳檢查、等待素材索引鎖、音訊提取及素材雜湊的進度。無進度的音訊提取與等待有時間上限，失敗會結束辨識狀態並保留原字幕。 [驗收](../../releases/daily-vm2-cover-studio-recognition-20261127/README.zh-CN.md)
<!-- daily-vm2-cover-studio-recognition-20261127:end -->

<!-- daily-vm2-save-grouping-performance-20261127:start -->
2026-11-27。FireRed 斷句先以批次時間範圍縮小字級證據，再沿用每段的對齊與停頓判斷。 [實測](../../releases/daily-vm2-save-grouping-performance-20261127/README.zh-CN.md)
<!-- daily-vm2-save-grouping-performance-20261127:end -->

<!-- daily-vm2-grouping-cache-20261127:start -->
2026-11-27。中文断句边界评分复用 jieba 词性结果，短字符串的原文比较复用清理结果。分词词典若改为运行时更新，更新处须清除词性缓存。 [前后对照](../../releases/daily-vm2-grouping-cache-20261127/README.zh-CN.md)
<!-- daily-vm2-grouping-cache-20261127:end -->

<!-- daily-vm2-bunny-keychain-20261126:start -->
2026-11-26。首頁「匹配文稿」使用和工作程序相同的對齊模型解析器判斷就緒，提示與時間來源也採實際配置的版本。 [實測與回退](../../releases/daily-vm2-bunny-keychain-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-keychain-20261126:end -->

<!-- daily-vm2-ja-playback-20261126:start -->
2026-11-26。日語斷句以實際字串對應的來源句約束時間。字級時間漂移時只在句內取值，局部回退拆句校驗失敗時保存原句。日語校對在安全閘門前過濾缺乏獨立證據的改字，診斷仍留回傳內容，提案及拒絕計數只使用通過預檢的改字。 [實測與回退](../../releases/daily-vm2-ja-playback-20261126/README.zh-CN.md)
<!-- daily-vm2-ja-playback-20261126:end -->

<!-- day1-source-recovery-20261126:start -->
2026-11-26 源码候选。断句按来源片段重建原文，先核对正文覆盖，再核对同说话人的实际播放顺序。合并冲突时保留受影响范围的原句，并留下可由 Studio 重试的来源跨度。 [复现与云端实测](../reports/archive/2026-11-26-day1-grouping-replay.md)
<!-- day1-source-recovery-20261126:end -->

<!-- daily-vm2-grouping-lyrics-r3-20261123:start -->
2026-11-23。中文辨識可將背景歌詞放在預設隱藏的說話人軌，AI 校對可複查部分術語修正，額外斷句複查預設關閉。 歌詞分類結果與交付檢查點一併保存，重試時沿用已分類的結果。 [實測與來源](../../releases/daily-vm2-grouping-lyrics-r3-20261123/README.zh-CN.md)
<!-- daily-vm2-grouping-lyrics-r3-20261123:end -->

<!-- daily-vm2-ultra-route-20261122:start -->
2026-11-23。時間軸仍選舊版官方相容模型、電腦只裝 Ultra 時，辨識會直接走 Ultra。啟動預檢和辨識任務共用模型路由，Ultra 自行檢查完整性及推論驗證。 [實測與來源](../../releases/daily-vm2-ultra-route-20261122/README.zh-CN.md)
<!-- daily-vm2-ultra-route-20261122:end -->

<!-- daily-vm2-pause-gpu-20261122:start -->
2026-11-22。中文 AI 斷句在分行前標出詞間停頓。回覆須保留原內容，失敗時保留原句。 [實測與來源](../../releases/daily-vm2-pause-gpu-20261122/README.zh-CN.md)
<!-- daily-vm2-pause-gpu-20261122:end -->

<!-- daily-vm2-bunny-handoff-20261122:start -->
2026-11-22。完成頁「交給兔白」按可選類別規劃修正，完成後逐類展示已修、未處理與可撤回的項目。 [實測與來源](../../releases/daily-vm2-bunny-handoff-20261122/README.zh-CN.md)
<!-- daily-vm2-bunny-handoff-20261122:end -->

<!-- daily-vm2-workflow-20261122:start -->
2026-11-22。獨立 JSON 頁沿用辨識紀錄的讀取程序。小報告可查看結構與文字，大報告以有限預覽和事件分頁呈現，搜尋與脫敏另存讀取完整來源。 [實測](../../releases/daily-vm2-workflow-20261122/README.zh-CN.md)
<!-- daily-vm2-workflow-20261122:end -->

<!-- daily-vm2-qwen-language-20261122:start -->
2026-11-22。Qwen Audio 3.1 錄音文件辨識使用服務端語言提示。自動判斷省略提示，明確拒絕提示的端點會重送一次並保留記錄。固定語言也分隔辨識快取。 [實測、來源與回退](../../releases/daily-vm2-qwen-language-20261122/README.zh-CN.md)
<!-- daily-vm2-qwen-language-20261122:end -->

<!-- daily-vm2-vad-onset-20261122:start -->
2026-11-22。字幕時間軸使用可信的 FireRedVAD 起音校準新語音區間的首條晚出字幕。同時起點及其他詞句的時間受保護，未驗證區間不觸發提前。 [實測、來源與回退](../../releases/daily-vm2-vad-onset-20261122/README.zh-CN.md)
<!-- daily-vm2-vad-onset-20261122:end -->

<!-- daily-vm2-grouping-hanging-words-20261122:start -->
2026-11-22。中文 AI 斷句會把行末依附詞列入複查，必要時提供規則參考切法。重試仍須通過原文、長度及必要邊界的檢查。 [實測、來源與回退](../../releases/daily-vm2-grouping-hanging-words-20261122/README.zh-CN.md)
<!-- daily-vm2-grouping-hanging-words-20261122:end -->

<!-- daily-vm2-grouping-retry-bunny-pointing-20261122:start -->
2026-11-22。中文 AI 斷句提示把可切位置標到原文中。局部重試最多四輪，仍由詞界與語法證據擋下退步的答案。 [實測、來源與回退](../../releases/daily-vm2-grouping-retry-bunny-pointing-20261122/README.zh-CN.md)
<!-- daily-vm2-grouping-retry-bunny-pointing-20261122:end -->

<!-- daily-vm2-grouping-offset-20261122:start -->
2026-11-22。中文 AI 斷句初答與重試會先修正有明確詞界佐證的一至兩字偏移。保護邊界保留，弱詞界和僅供提示的語法問題仍交由原有局部重試處理。 [離線回放、來源與回退](../../releases/daily-vm2-grouping-offset-20261122/README.zh-CN.md)
<!-- daily-vm2-grouping-offset-20261122:end -->

<!-- daily-vm2-rejected-repair-20261122:start -->
2026-11-22。完成頁按校對紀錄與字幕證據找到唯一的字幕，回覆採納需獨立辨識或完整詞庫佐證。處理狀態與工程一同保存，待處理數字按當前報告更新。 [實測與限制](../../releases/daily-vm2-rejected-repair-20261122/README.zh-CN.md)
<!-- daily-vm2-rejected-repair-20261122:end -->

<!-- daily-vm2-completion-repair-20261121:start -->
2026-11-21。完成頁的「交給兔白」在已保存工程的獨立副本處理，再比對原檔身分並寫入。先保存可讀回的復原紀錄，再替換工程檔。未對應到各區間的複聽回覆保留待確認，單筆撤回後仍會提醒整次還原可能影響後續人工修改。 [實測和回退](../../releases/daily-vm2-completion-repair-20261121/README.zh-CN.md)
<!-- daily-vm2-completion-repair-20261121:end -->

<!-- daily-ff1e-firered-journal-20261121:start -->
2026-11-21。FireRed 模型正文與時間戳經適配器分別校驗。退化窗口保留實音分段複核證據。缺口於採樣層裁切，將服務端詞、句及來源資訊映回同一時鐘。普通快取、分片、分組前草稿及交付檢查點都綁定採納契約。 [本次驗證](../../outputs/ff1e-firered-recovery-20261121/README.md)
<!-- daily-ff1e-firered-journal-20261121:end -->

<!-- daily-s5-subtitle-repair-20261121:start -->
2026-11-21。AI 斷句先檢查受保護單元的長度，定向重試使用來源 ID 和已拒絕斷點。未通過的範圍保留原始來源斷點，既有本機斷句仍可在明確關閉 AI 時執行。分句和定稿快取都綁定新版契約。 [實測、來源與回退](../../releases/daily-s5-subtitle-repair-20261121/README.zh-CN.md)
<!-- daily-s5-subtitle-repair-20261121:end -->

<!-- daily-vm2-cumulative-20261121:start -->
2026-11-21。MOSS 與 FireRed 的混合辨識使用重疊區的字級證據補充漏字。分句檢查同批次中需修正的邊界，受控樣例已驗。 [實測、完整來源與回退](../../releases/daily-vm2-cumulative-20261121/README.zh-CN.md)
<!-- daily-vm2-cumulative-20261121:end -->

<!-- daily-vm2-editor-recognition-20261119:start -->
2026-11-19。已完成的獨立中文辨識可補充主辨識漏段，完成結果保留補字來源及試聽提示。 [實測、完整來源與回退](../../releases/daily-vm2-editor-recognition-20261119/README.zh-CN.md)
<!-- daily-vm2-editor-recognition-20261119:end -->

<!-- daily-vm2-ultra-ai-20261118:start -->
2026-11-18。Ultra 顯卡查詢最多 15 秒，裝置與精度探測最多 300 秒。AI 斷句及校對的最後重試提高輸出額度，並為已知模型上下文預留輸入空間。 [實測、完整來源與回退](../../releases/daily-vm2-ultra-ai-20261118/README.zh-CN.md)。
<!-- daily-vm2-ultra-ai-20261118:end -->

<!-- daily-vm2-ai-transitions-20261118:start -->
2026-11-18。詞庫新增折疊域名對照和日語假名讀音提示。日語斷句可用帶編號的候選邊界；校對與斷句補救共用輸出預算策略。DeepSeek 官方端點選用嚴格工具回覆時仍驗證格式並按錯誤類型退回 JSON。 [實測、完整來源與回退](../../releases/daily-vm2-ai-transitions-20261118/README.zh-CN.md)。
<!-- daily-vm2-ai-transitions-20261118:end -->

<!-- vm2-grouping-keyboard-20261118:start -->
2026-11-18。中文 AI 断句的校正预算按批次稳定分配；同批多个待查窗口合并进有界请求。明确的长度、术语、数值和来源边界受硬约束，推断的词法风险优先交由模型复查；本地回退在边界不可靠时保留原文和待审原因。
<!-- vm2-grouping-keyboard-20261118:end -->

<!-- vm2-ultra-preflight-20261117:start -->
2026-11-17。对齐预检、模型目录与 Local Head 都使用 recognition/asr.py 的 selected_qwen_aligner_backend，解析当前运行快照里的 Ultra/官方配置，再选择锁定项；不再只凭原始 firered_asr_backend 判断。
<!-- vm2-ultra-preflight-20261117:end -->

## 2026-11-25 Haas 日语本机识别

Windows x64 的 Haas 路线使用 CrispASR 0.8.55，可在工坊独立配置 Q4_K、Q8_0、F16 和 CPU、CUDA。工坊用同一日语样本生成对应精度和装置的验证回执，首页按该回执更新选项。权重和必要 DLL 发生变化时需要重新验证。

正式队列把已有语音范围交给 Haas，窗口最长 30 秒，同批窗口共享一次模型装载。CrispASR 的有效 token 时间转换到工程时间轴，日语校对与断句继续走现有流程。需要多字 token 的内部字界时可选日语对齐。独立区分说话人时复用 ECAPA。 [实测与限制](../../releases/daily-haas-workshop-20261125/README.zh-CN.md)

## 2026-11-17 识别顶部任务条已完整移除

app/background_recognition.py只保留后台队列状态与可靠交付引用，不再创建或挂载顶部任务条、下拉框及专用按钮。识别中、切主页/进度页/工作台、所有终态及再次识别均没有该视图或占位。原结果页、工程库、历史与重试入口、逐视频交付及后台编辑保持。正常MainWindow验收沿scripts/verify_editor_background.py，acceptance/editor_background_audit.py检查开始、运行中切页、终态与重试，并保存主页和识别进度页截图。

<!-- glossary-conflicts-position-20261116:start -->
2026-11-16。术语管理页继续由glossary/main_ui_glossary.py拥有。冲突筛选复用后台本批/当前库摘要，只把实际冲突声明归属映射到当前库卡片，不修改confirmed/reference/hidden状态。glossary_term_cards.py按稳定概念ID、仍存在的可见邻项和相对像素位置恢复列表；显式搜索/筛选/切库与用户滚动优先。multilingual_terms_ui.refresh不再在恢复滚动后调用会再次滚动的视图setCurrentIndex；名称面板改变列数也复用同一恢复。卡片显示与本批/AI/导入/分享共用原header动作流；冲突项仍为termSegmentButton。[本轮验收](../exec-plans/completed/2026-11-16-glossary-conflict-filter.md)。
<!-- glossary-conflicts-position-20261116:end -->

<!-- vm2-bunny-harness-glossary-20261116:start -->
2026-11-16。DeepSeek词库更新先由软件搜索和读取资料，再交模型整理，来源绑定实际检索回执并核对词条拼写；缺少资料时不把模型猜测直接作为已核实词条。文件导入与AI整理先回到预览，确认保存才写入原有词库格式。[完整交付](../../releases/daily-vm2-bunny-harness-glossary-20261116/README.zh-CN.md)。
<!-- vm2-bunny-harness-glossary-20261116:end -->

## 2026-11-15 逐视频可靠交付

2026-11-15。候选改为Shift+F选择、Shift+A/D循环、Shift+E即时采纳、Shift+S回同一正文，旧数字绑定退役。批量视频可靠保存后逐个开放校对，其余继续后台；整批收尾不重存已交付工程，人工文字、时间、切割和删除保留。已接续最新保存/恢复日常并换入原2ByteASR.exe；候选与原入口各44项核心、各44项缩放检查及实际327秒WAV/MP4导出通过，同GUI SHA、自然退出0。源码旧断言与实体IME/多屏、真实ASR/云端和耐久限制分列，公开安装包未更新。完整实现边界见[当前源码架构](../../sources/completed-20261116/editor-background-20261115/source/docs/architecture/recognition.md)及[本次交付](../../releases/daily-editor-background-20261115/README.zh-CN.md)。

<!-- timeline-local-only-20261113:start -->
2026-11-13。主页与Studio共用的时间戳选择器仅允许本地、具备TIMESTAMP或ALIGNMENT能力且有执行绑定的模型；日语CTC沿用父对齐器依赖。能力声明与独立执行用途分开，最终提交也拒绝云端时间戳请求并保留旧选择。当前实现与完整来源见[日常交付](../../releases/daily-timeline-local-only-20261113/README.zh-CN.md)。
<!-- timeline-local-only-20261113:end -->

## 2026-11-12 日语独立参考与校对绑定

reference_projection按音频窗与顺序文字跨度取局部参考；窗口覆盖和局部关联分别记录，不把67窗当67条字幕。qwen_generation记录真实输入时长、语言、token数量、EOS/停止原因；只有实际命中预算才对原PCM单窗重试一次，未知停止/仍截断不投票。非中文任务主动省略中文术语提示，并记录准备长度和省略原因，保持独立声学参考。

MOSS Pro的0.78保留为旧流程兼容数值，provider_source明确标不可用的适配器默认值；ASR证据和QC不当作声学概率。japanese_correction区分表记、已确认别名、独立局部证据与待试听语义候选，不用中文长度或拼音代替日语判断。polishing的from只针对主稿指定跨度；source_id/疑点ID/最终cue ID有独立契约和拆并来源，不因词库关闭丢失已有校对。

subtitle_translation继续按工程顺序、跨说话人邻文和稳定ID请求/回填。记录扩展保存语境依赖，原文或邻文变化使相关译文待更新；旧记录只保存明确标记的首次观察基线，人工origin仍阻止自动覆盖。此次本集395条译文无缺失/额外ID和源文SHA不一致；具体错译仍待原音标注。见[决定](../adr/2026-11-12-subtitle-location-group-and-review-lineage.md)与[计划](../exec-plans/active/2026-11-12-japanese-quality-and-studio.md)。

## 2026-11-11 主稿保留与来源追踪

low-share-v2只保留并记录低占比角色，不能删除有效主稿。旧系统忽略可由精确cue缓存恢复；同人、明确segment引用和唯一文本才可修复旧父span。临时ASR到最终cue沿segment/字符来源映射，保存事件使用committed result_ref计数。语音覆盖检查同时记录文本身份，时间收紧不再自动表示丢字；旧记录保留且不冒充已试听。日语合并联合父span，实测词法/时长/字数/硬边界合格的AI断点冻结。group-v68/timing-v21只失效派生缓存。翻译语境身份增加邻句/说话人/地区与迟到写回保护，全方向数字校验仍待完成。

详见[身份与显隐所有权](../adr/2026-11-11-subtitle-identity-and-layer-visibility.md)及[执行计划](../exec-plans/active/2026-11-11-recognition-bilingual-integrity.md)。


## 2026-11-11 AI 结果优先与显示交接

grouping.call_grouping_api先用ai_boundary_policy.inspect只读验收；retry_quality_windows只拥有违规段及只读邻文，minimal_fallback只在未解决窗口内构造。cues_from_quality(repair=False)和全批汇总保持AI边界，Studio keep同样不再隐式拼句。每cue的grouping_origin及boundary_receipt保存在现有segmentation_source_spans扩展中。group-v67、quality-v6、grouped-v11和timing-v19失效派生缓存，音频、ASR和校对身份保持。

display_timing区分声学分类和编辑显示决定。200ms内的尾端交接按阅读预算收至下一起点；短答、内含/持续/三条重叠、人工约束保留。protect_runtime_display_tails拥有最终分类及输入签名，refresh_final_cue_reviews复用该计划，不再用粗来源区间把合法尾留重新计成未知重叠。详见[所有权决定](../adr/2026-11-11-ai-boundaries-and-editorial-handoffs.md)。

## 2026-11-11 显示连续性与位置租约

display_continuity统一200ms微缝与500ms候选上限。较大间隙需要同一表达来源证据，锁定轨道、人工边界、素材跳切和最长显示时长参与筛选。Cue起止继续表示现有显示区间，发声与词时间保留在原证据中。自动尾留使用既有可扩展元数据记录基线显示区间、结果、理由和阶段，缓存及工程保存保留该回执。

最终链路先保护原声学收尾，再统一映射帧边界并衔接显示。前结束与后开始使用同一值及半开区间，合法尾留再次经过保护时仍可识别。timing-v18只更新派生显示策略，上一轮group-v66和quality-v5继续生效。

continuity_layout按轨道、说话人和字幕角色识别明确的局部后继。位置短时租约、当前文字可见性分别处理。新进入者围绕固定实例分配，同一时刻续接优先，安全单人入口恢复紧凑。组件由实际重叠与竞争进入构建，单人长链远跳使用局部索引。最多预读64个后继和5秒局部高度包络。

预览、ASS后台及视频使用实际字体文件墨迹统一度量，并计入描边、阴影、背景和动效包络。完整计划在导出分流和裁切之前产生，混合静态/动态分流及片段继承该计划。可见性过滤在显示、布局和导出共用。衔接入口保留单次可撤销事务，多选限定内部范围，单选作为焦点仍处理当前工程，长批次可取消。

源码与逐项验证见[完成计划](../exec-plans/completed/2026-11-11-display-continuity.md)。

## 2026-11-10 分组决策链与失败样本

当前源码候选在tmp/grouping-decision-20261110/source，日常尚未替换。BoundaryQuality先以词法/句法依存约束构造候选，再在受真实硬边界约束的窗口内一次重建。完整表达需要上下文证据，不能把所有短来源块硬锁；主谓POS偏好为软成本，明确新增拆词不能被长度收益抵消。can_join需要正面附着证据，查看右侧开头是否有后续谓语。修整每轮重新判断邻接关系，在同次调用内收敛。

group-v66、quality-v5与中文提示v2仅失效相关派生分组/显示缓存。实际请求和tokens/POS、词典哈希、断点添加/删除理由可回溯。重试读取当前问题，只把required真实硬边界传为必须保留，stable不是远端硬锁；任务预算按稳定批次与批内严重度使用，主请求仍并发。原样且违规与原样合格分开记账。

对齐块负责时间，词法词负责内部保护；没有对应真实观察的内部端点标为估计。来源/换人/重叠边界保持，原source11/13需进一步声学核对。显式不可拆单元超过14字时保留局部冲突，禁止以拆词掩盖。详见[执行计划](../exec-plans/active/2026-11-10-grouping-decision-chain.md)。

## 2026-11-10 显示补偿与真实发声

normalize_cue_times为自动结果增加阅读时间时，以全体字幕中下一次开口限制新增部分，保留输入发声终点。原先同轨碰撞后整句后推的处理已撤出。时间锁定的输入保留自身区间，尾部补偿保存本次输入和输出的运行时记录，重复执行保持幂等。

最终display_timing仍先读取可靠完整词级对齐，再参考未添加编辑填充的来源区间。单声道VAD、说话人标签或轨道差异均不构成独立同时发声证据。已验证独立区间进入真实重叠保护，未知范围保留并带原区间和调整依据。最终帧映射将共同端点映射到同一个首个可用帧，声学尾部保持在完整词之后。

新识别的中文和空白分词语言均保留自然停顿，自动链路取消500ms填空。用户主动衔接短间隙与旧工程交接边界预览继续通过可撤销命令应用。Studio词级重断句已按词边界保留停顿，选区重识别沿ReplaceRangeCuesCommand替换旧ID并校验重复应用。本轮复核了这两个入口。

## 2026-11-10 中文完整表达与14字上限

中文统一走group_subtitles/call_grouping_api、BoundaryQuality与最终输出检查。profile为14/14/14，实际中文指导词明确上限内完整表达优先一条，逗号、连接词和短气口作为可选证据。unnecessary_boundary允许局部重评自动断点，真正硬边界、独立应答和来源归属继续受保护。修整在一次调用内收敛，fallback复用同一质量层。

group-v65、quality-v4与中文独立提示词政策共同区分派生缓存，grouped/grouped_local/final_timing显式依赖质量版本。共享供应商协议版本保持，使音频、ASR及校对缓存可复用。SourceIndex的content_exact源位置、原始标点空白与grapheme完整性分别校验，原生词时间和FireRed字时间分别处理。不可拆单元超过14字时保留局部冲突复核，其余字幕继续交付。详见[决定](../adr/2026-11-10-chinese-complete-expression.md)与[验收](../exec-plans/completed/2026-11-10-chinese-complete-expression.md)。

## 2026-11-10 语音范围与重叠候选

speech_coverage-v2将语音核验、疑似语音和处理失败分别记账。单路VAD高分与成功空结果只保留待试听入口，独立核验或交叉支持才可成为确定恢复依据。成功空恢复停止自动重试，失败保留原始原因。现有metadata中的decisions保存音源版本和确认范围，原始gaps与attempts保持。speech_recovery_project重新投影旧工程，ConfirmNoSpeechCommand通过原事务支持批量确认、保存及撤销。

source_candidate_mapping只派生关联，原始ASR证据不改写。它在原源段时间索引中核对输入通道、局部文字锚点与竞争上下文，保持原候选、来源、时间、可用字时及未知身份。不同模型的说话人标签不互认。一个源句可以投影到多个显示字幕，局部候选重建保留其余全文，不能确定位置时保留归属待确认任务。正常多人重叠的邻人文字不参与当前字幕冲突比较。

最新1413条工程的长句和短应答共享源段引用，旧字时投影将长句FireRed尾部归到短应答。真实来源夹具、原工程及原视频已回归。识别任务的运行标志与语音范围计数分离，提交、取消和工程切换后校验异步任务归属。

## 2026-11-10 洛克长片的上下文断句

group-v64、grouping-quality-v3与grouped-v10共用上下文质量层。句法证据在受保护说话人轮次内构造，补语、使役主语与限定名词短语保留黏合，完整重复单元边缘作为可选点。源与模型一致的边界可覆盖低置信HMM猜词，显式词条、数值、相邻人名组件与句法依存继续优先。DP保留合理原边界，子句边缘仅作为新增候选的有据偏好。

ready分片保存并核对断句逻辑与质量层身份。旧整包需重新走派生阶段，输入身份保持可复用的上游识别、字级时间与校对缓存。完整来源与39批原回答用于确定性回放，保存后的复核保持原有争议及151条语音缺口。新提示词的真实服务效果与全片原音听审仍待验。

## 2026-11-10 模型工坊推荐与模型位置空间检查

model_workshop 的 CANONICAL_MODEL_ORDER 将 mosi_moss_pro 排在首位，_browser_groups 让该卡同时属于 primary 与 api。其余在线卡保持 api 浏览分组，能力选择仍由 _model_roles 决定。recommended 控制卡片与详情推荐说明。model_benchmarks 的四个本地速度参考分使用 tier 依据和体验校准说明，界面继续显示“约”。

download_models.ps1 的 Get-FreeSpaceBytes 对盘符调用 DriveInfo，对 UNC 调用 FileSystemObject。无法读取剩余空间时返回空值并显示跳过提示，已知空间不足仍在下载前报错。下载器、完整性检查及重试缓存沿既有路径。[主机源码接收与验证](../exec-plans/completed/2026-11-10-vm2-models-merge.md)。

## 2026-11-10 字幕学习的确认边界

个人学习候选保存在独立学习账本。字幕修改只采集局部词语证据，正式识别热词、替换、校对检索及导出通过mapping_is_confirmed与snapshot_glossaries取得已确认数据。精确旧自动来源由统一确认门隔离，旧冻结快照也在TermEntry构造时重判。候选或忽略记录不能经快照/检索缓存取得实际使用资格。译名冻结索引遵守显式确认与启用标记。

正式确认通过confirm_learning_candidate按映射原子写入，保留原规范词所有权及启用设置。正式存储各正常写入入口使用同一可重入文件锁，候选状态在正式提交后逐条落盘。来源不明历史条目的资格交由用户主动检查。[确认权限与兼容决定](../adr/2026-11-10-explicit-terminology-learning-review.md)。


## 2026-11-09 Studio 重新识别的任务归属

单句重新识别从 GUI 线程捕获工程与模型快照，后台仅发送带运行 ID 的进度和建议。结果在当前字幕输入版本匹配后才展示，采用继续走既有建议流程。当前时间轴的局部音频复用正式音频图，保留剪辑、素材、音轨和增益选择。空文字和超过单句 30 秒处理范围会明确保留原文并报告原因。

既有工程识别的实际 stage_started、ASR、云端批次与保存事件进入同一 SubtitleTask。旧作业 ID 在宿主事件入口被过滤。远端阶段缺少精细进度时只显示阶段与等待时间，固定原始输入范围一直保留到结果交付。写出的独立工程与当前窗口待采用状态分别显示。断句规则主体和具体检查见 [Studio 架构](studio.md)及[本轮计划](../exec-plans/completed/2026-11-09-ai-subtitle-tasks.md)。

## 2026-11-09 区间替换与自动人物整理

本轮源码根为tmp/issue-remediation-20261109/source。range_recognition.splice_range先接纳、裁剪有效字幕，再分配任务域人物。空有效结果保留原区间。结果键、工程身份、区间、来源版本、剪辑和字幕签名共同约束交付，重复和乱序结果受到保护。确认期间外区更新采用最新数据重新规划，迟到译文需要确认，切割草稿保持当前编辑。

ReplaceRangeCuesCommand将字幕、人物、证据、译文、收据及自动轨道作为一次事务和撤销提交。失败回滚并移出失败撤销项。range_auto_speakers沿既有generation_metadata记录自动人物初值，整理检查整个工程引用并保留手动配置、导入轨、主要身份和用户声纹目标。旧自动人物需要历史映射和默认配置作为来源证据。人物管理中的整理命令可撤销，保存重开沿原工程格式。

<!-- translation-vad-joint-daily-20261108:start -->
## 2026-11-08 译文与有界 VAD 的联合日常

译文规则快照、有界 PCM 与特征提取已合流到包含语音覆盖 R6 和 Qwen 断句的源码。普通和 owned worker 显式传 30 秒分块，worker 自身也有安全默认。阶段缓存和 ready-shard 使用实际后端回执与新算法身份。

本次保留 R6 的实际模型概率帧，按当前负责区间取值，同强度的相接区间按概率帧数加权。父片裁切无法重算分数时记为待确认。能量检测的真实区间与保守处理保留范围分开，覆盖账本只使用真实检测证据。

最终产品10baf0d6、2120运行输入，实际部署与验证见[联合日常](../../releases/daily-translation-vad-joint-20261108/README.zh-CN.md)。
<!-- translation-vad-joint-daily-20261108:end -->

## 2026-11-08 全片语音覆盖与局部恢复

语言接纳与语音覆盖分别记账。speech_coverage使用区间并集和累计最大结束时间核对独立VAD与有效文字，记录生成、解析、跨窗合并、接纳、筛选/对齐、断句及最终字幕的首次缺失阶段。FireRedVAD保留原始平均模型概率，低置信和能量检测只待确认。

本地MOSS保留原输出后以有界小窗恢复，成功普通窗口使用音频/模型/边界/规则绑定的检查点复用。Moss Pro内部缺口进入共享核验，显式拒绝继续保留服务分类，逐缺口计算已恢复与剩余范围。工程将账本放现有metadata，区间恢复沿现有事务保护外区、身份、译文和撤销重做。[长期约定](../adr/2026-11-08-speech-coverage-ledger.md)。

# 识别环境、有效来源与结果交付

2026-11-06，说明 #12–#15 本轮改变的边界，不改识别结果、工程或 settings schema。

`subtitle_core.check_runtime` 只验证 GUI/队列使用的依赖；Pillow 字体模块在耗时识别前验证。模型包由 `asr.check_selected_worker_dependencies` 调用真实 worker 解释器选择器，复用 `environment_probe.py` 的有界子进程启动与依赖探测；预检不加载模型。真实 worker 保留导入、启动和执行失败检测，错误指出解释器和模型工坊。源码 MOSS 的部分 ECAPA 仍在队列进程，speechbrain 检查保留。

`cue_cleanup.prepare_effective_sources` 只用于识别来源；严格的纯控制标记在校对/分组快照与缓存前排除，原 ASR 响应、审计和保留行的ID不变。旧派生字幕的清理必须先通过完整来源契约并确认source_spans，不能按文字/时间相似猜归属。真正文字恢复按规范化正文偏移回到原文行和标点边界；完整来源、说话人、时间和protected_boundary校验保留。

污染的终态/分片缓存逐项拒绝，不清除原 ASR 或正常缓存。全静默需要无语音证据；unk不是静音。原工程加载/保存/导出不调用识别来源过滤。

布局与工程写盘共同进入保存异常边界；失败保留旧工程、恢复副本和delivery检查点，交付状态为needs_recovery。没有成功提交的工程不得成为成功引用。

[执行与验收](../exec-plans/completed/2026-11-06-github-issues-11-15.md)

# Recognition 管线架构（ASR 三路仲裁）

<!-- qwen31-grouping-quality-20261108:start -->
## 2026-11-08 长源段与断句质量

本轮已纳入 `tmp/daily-translation-vad-20261108/source` 的最终联合产品10baf0d6，并进入本机原日常入口。它包含语音覆盖R6、译文名称与VAD修订；程序66f0525a及安装包的实际核验见执行计划。

中文断句通过 `grouping_quality.SourceIndex` 编号并从同一正文切片重建，保留标点、大小写、组合附标与 emoji 的原始位置。来源契约继续负责 JSON、覆盖、顺序、说话人与时间；独立质量层负责长度、完整词、词性依赖、专名、数字、英文、转折和真实停顿。已通过验收的模型断点保留，失败窗口由统一 DP 原子调整，记录原位置、新位置、前后文字与接纳理由。

单源段超预算时，`grouping_quality_request` 按最终序列化请求及当前输出预留建立请求子块。源段 ID、局部及全局正文跨度、原文跨度、有效词时间与 source-seconds 归属保留。邻文只读，接缝进入完整来源质量检查。Qwen 原生词优先按句 ID、通道及合法时间归属，API 句段来源和最终字幕边界的声学依据分列。

异常区域可以有限纠错，全任务最多两次，额外输出预留4096 tokens、额外时间预算12秒，每次至多6秒。正常批次单轮。不可兼容的词长、时间或索引约束明确待复核。通过质量验收的正文与断点在后续显示阶段保留，帧量化、尾帧和短间隙衔接属于显示加工。

本轮使用 group-v62 和 grouped cache v8，原始 ASR、音频、独立声学证据及校对签名的回归分列。人工编辑继续沿工程事务保护，不接受 Stage 9 的 ASR 守恒回写。详见[决定](../adr/2026-11-08-grouping-quality-source-windows.md)与[执行计划](../exec-plans/completed/2026-11-08-qwen31-grouping-quality.md)。
<!-- qwen31-grouping-quality-20261108:end -->

<!-- translation-vad-20261108:start -->
## 2026-11-08 独立候选的译文快照与实际 VAD 后端

本节对应以已安装 0.9.6 R9 恢复的独立源码 `tmp/translation-vad-20261108/source`。任务启动时冻结方向明确的 `translation_terminology`。自动翻译、声学处理期间的并行翻译和最终工程写入复用同一快照，分片检查点的身份也包含这份配置。原文纠错库继续由自己的解析器使用。

`recognition_translation` 与 Studio 共用 `subtitle_translation`。已确认的补充词对进入同一有效规则，Unicode 归一化、最长名称与别名匹配在请求、结果校验和旧 AI 译文状态中保持一致。请求缓存仍考虑上下文，名称校验和待更新判断只检查当前句。带语境说明的缺名结果需要定向修复或明确复核，不能直接作为成功缓存。

`firered_vad_worker` 先按 PCM 样本索引读取最长 30 秒中心块及两侧 0.5 秒上下文，再提取特征。模型加载一次，内存失败最多两次缩块重试。父进程的 PCM16 写出和轻量 RMS 同样有界。普通与 ready-shard 缓存保存请求后端、实际后端、降级原因、范围、状态和算法版本，旧无来源缓存与降级结果不作为正式 FireRed 命中。

轻量结果的实际检测区间保存在回执中，后续 ASR 处理采用保守保留范围，避免依据能量漏检删除可靠文本。此范围不能作为独立人声尾部证据。FireRedVAD 与 FireRedASR2-AED 分别记录模型状态，取消沿原有任务令牌传播。

[本轮计划与验证范围](../exec-plans/completed/2026-11-08-translation-vad.md)
<!-- translation-vad-20261108:end -->

2026-11-06独立源码修订：GUI/队列检查本身的依赖，所选引擎经真实 worker 选择器在其解释器做有界预检，实际导入仍归 worker；源码 ECAPA 的 speechbrain 仍属于队列进程。纯 ASR 标记在形成有效主稿及分组快照/缓存前剔除，保留原审计和来源ID；回写与旧派生字幕清理以完整来源契约/字符跨度为依据。布局和写盘失败保留结果检查点、旧工程与恢复副本，交付记needs_recovery。未改用户数据schema，也未替换日常EXE。[来源与验收](../exec-plans/completed/2026-11-06-github-issues-11-15.md)。

<!-- cloud-preview-integrity-20261105:start -->
## 2026-11-05：文字请求预算、思考与可恢复断句

本轮实现位于 `tmp/cloud-grouping-preview-20261105/current-source`，已合并当前日常0.9.4＋术语/颜色R7；共享根源码与日常EXE没有覆盖。

`providers/subtitle_request_policy` 统一输出预算与一个明确支持的思考协议。既有 settings schema=1 增加每角色 `max_output_tokens`（默认10000）、`enable_thinking`（默认false）与 `thinking_protocol`；缺字段沿用已知字段合并机制，显式4096等值保留。ProviderSnapshot将这三项加入公开无密钥身份和缓存指纹；RunOptions/任务日志的既有配置快照冻结它们，恢复保存的显式选择优先于后来的偏好。输入预估、输出上限和上下文总量分列；已知模型不支持预算时明确拒绝，不静默降低。

Chat Completions只发送一种已知/明确选择的协议；Responses使用自身reasoning对象，未知中转记能力未知。完整响应以finish_reason/content/usage分类；reasoning_content和typed reasoning block不能充当业务JSON，缺reasoning token明细保留未知。兼容性记录可指出服务器拒绝的参数；低思考、不支持关闭和关闭请求被忽略均不冒充已关闭。Cloud grouping子请求、原始响应/结束原因、校验/修复、采用来源及缓存通过batch_id/parent_batch_id关联；成功来源保持cloud_direct/cloud_repaired，回退是独立来源。

12字舒适目标不再强制切完整来源；中文/日文/空格语言保持各自硬限制与索引单位。语义重启与长句DP之后检查受影响相邻窗口，短尾只在原字词边界、来源边界和真实停顿内重选切点，不拉长有效对齐。不能改善时保留真实声学范围并记录原因；正文/顺序/来源/时间守门保持。grouped只收验证通过的云端成果，grouped_local保留本地职责；请求指纹与group-v61规则防止旧失败/回退缓存盖住新请求。

[完成计划](../exec-plans/completed/2026-11-05-cloud-grouping-preview-integrity.md)。
<!-- cloud-preview-integrity-20261105:end -->

<!-- startup-language-guard-20261104:start -->
本轮实现位于`tmp/studio-edit-integrity-20261104/source`，以下实现路径及命令相对该独立检出。
2026-11-04源码修订：启动自检的中文语料显式使用`language_scope('zh')`，退出或失败后恢复调用方语言，不改变真实任务断句配置。日语任务此前会让中文样例走日语规则，返回`[11,14]`而非中文预期`[7,14]`。运行日志在自检前建立，字数/时钟、输出事务与其它硬失败保护保留。

完成卡只把已读取且有字幕的工程计为可用结果；当前工作台有匹配工程或范围事务明确返回成功才显示同步。部分可用结果标示“部分结果”，空结果不声称同步。范围交接回调采用真实提交返回值，失败不报成功。真实队列守门、后续失败保留有效输出和已有工程的证据见[计划](../exec-plans/completed/2026-11-04-studio-edit-integrity.md)；本轮没有新增付费请求或验证外部模型质量。
<!-- startup-language-guard-20261104:end -->

<!-- directional-translation-20261103:start -->
## 2026-11-03：原文与翻译术语独立冻结

RunOptions/RuntimeContext保存本次translation_terminology；原文的active glossary snapshot保持原义，另保留停用时的source selection。pipeline_runtime将两套配置随工程写入。recognition_translation从最终已接纳cues构造TranslationSource，与工作台单条/批量/重译使用同一翻译核心；不会把尚未应用的原文建议当作输入。只把方向匹配且命中正文/上下文的规则放入请求，语境/同形歧义保留人工核对；用户指定名漏用会退回重试。规则冲突候选可查看，不覆盖用户约定。原文库和既有schema均不迁为跨语言库。
<!-- directional-translation-20261103:end -->

<!-- recognition-durable-recovery-20261103:start -->
## 2026-11-03：识别任务从开始记账，工作进程与页面分离（独立候选）

`recognition/task_journal.py`在耗时工作前创建稳定任务；脱敏配置另存带摘要的不可变文件，最终报告只是产物。`executor.lock`的操作系统锁拥有执行权，进程退出后才可接管；取消不自动恢复。历史页扫描账本并兼容旧报告，同ID的恢复另记执行尝试，单条损坏不影响其余记录。

现有阶段缓存登记为任务依赖，新增FireRed逐窗、翻译成功批次和最终交付检查点。完整产物先flush/fsync与原子替换，再发布完成回执；按输入、配置、模型/规则及内容摘要校验，已发布但尚未登记的产物可核验接纳。终态检查点可单独生成工程/报告，并保留仲裁、时间证据、校对回退和审核列表。未完成任务的缓存依赖不进入普通清理。

`queue_process`把整条识别和工程组装放入受监督的独立进程；MainWindow持有监督线程，页面不拥有任务。Windows Job Object回收自有进程树，进程外诊断记录故障模块/原生栈与本地转储，转储不进入支持包。匿名管道传递运行凭据，任务文件不保存密钥；工作进程先安装冻结配置再加载旧流水线全局变量。回调同时绑定job_id和执行尝试对象，避免同ID续跑受旧回调影响。

中文MOSI原生全对话且无额外全局复核的路径，可在对应FireRed区间齐备后校对/断句，不再等完整小时声学证据。FireRed驻留单进程、按空闲显存/内存取1/2/4批量并逐窗落盘；完整重叠计划保持窗口归属。上传、远端在途、CPU、文字请求与活动分片分别限额，并每两秒更新资源预算。最终说话人统一、边界校验和发布仍汇总处理；需要全片决策的方案保留依赖。来源段ID在收集边界命名为全任务唯一，校对失败统计聚合所有分片。

MOSI在提交前持久化客户端请求意图，取得远端ID立即保存；已知任务优先查询。丢失/损坏回执、超时或部分上传均可能已被服务端接收，标记提交待确认，不自动重提，也不臆造供应商幂等接口。详见[所有权与持久化约定](../adr/2026-11-03-recognition-task-journal-and-process.md)、[候选与实测边界](../../releases/candidate-recognition-recovery-20261103/README.zh-CN.md)。
<!-- recognition-durable-recovery-20261103:end -->

<!-- daily-manual-language-20261102 -->
2026-11-02：当前日常已纳入手动源语言优先R3。用户手动选择保留，文字疑似冲突仅汇总观察；只有自动判断可以采用检测结论。有效候选继续处理，真实空结果继续保护旧字幕；保持原语言可复用，改变语言需主动核对。PCM身份/范围、父子任务语言、撤销及译文绑定保持。语言证据与远端请求能力分开记录，本实现不向MOSS臆造language参数。见[决定权约定](../adr/2026-11-02-manual-source-language-authority.md)及[最终日常与验证](../../releases/daily-export-recovery-20261102/README.zh-CN.md)。

<!-- moss-empty-recovery-20261102:start -->
## 2026-11-02：取得转写与交付字幕分别判定（源码候选）

本轮基于0.9.1固定源码的独立分支，不代表当前日常EXE已经更新。`transcript_delivery`区分候选、接纳、待恢复和最终字幕；零条全片隔离为`needs_recovery`，有可用字幕且局部待恢复为`partial_recovery`，VAD无人声与请求/解析失败分别记录。诊断工程不能作为正常字幕成功凭证。

`language_diagnostics`只审核源文，按请求内有界局部时间窗重算，不直接采用旧回执中的文字猜测；拉丁语言还要求多种不同常见词支持，短句/专名与冲突请求的证据不足尾段保守处理。文字特征和人工确认均不伪装成声学语言验证。`transcript_acceptance`保留完整原候选及来源，审核签名依赖输入、源语言、源文和策略版本；失效决策留历史，原云端响应不覆盖。

`candidate_reprocess`的复用操作须明确核对。`candidate_audio`在后台核对原工程音频图、输入来源SHA、样本范围与PCM摘要，复用原分析缓存精确切片；float32 WAV避免再量化/重采样，仍接回普通对齐、断句、翻译与工程保存。输入或身份不符时保留候选，不自动付费重跑。明确云端重转写则用本次任务的请求代次隔离primary聚合结果与native-asr任务/原结果；不改MOSI请求语言协议，不强塞language参数。

恢复的范围语言来自本次子任务回执，不沿用父任务初始语言；整片一致修正才更新工程语言，语言与范围字幕一起撤销。部分恢复只替换异常范围，普通文件导出读取真正可用字幕。[计划与验收](../exec-plans/completed/2026-11-02-moss-empty-recovery.md)。
<!-- moss-empty-recovery-20261102:end -->

<!-- long-media-pipeline-architecture-20261101:start -->
## 2026-11-01：长素材按就绪分片推进（候选）

`streaming_audio`一次解码规范PCM，公布已写样本/原生切点；MOSI worker可先读首片，尾部仍继续生成。每片VAD形成独立依赖，输入未知时长/多音轨仍走现有规范解码。`streaming_input`拥有源及取消，`streaming_recognition.LongMediaPipeline`按完成事件消费MOSI并驱动已有初始对齐、校对、断句和最终整理；稳定后并行翻译与最终声学处理。有界活动分片、落盘等待输入及稳定版本控制保护乱序/重试。显式非中文MOSI+已选强制对齐/关闭复核且无独立复核、词库搜索/恢复的兼容方案启用此路，其它方案保留原路径，不额外开启Qwen-ASR。

`alignment_audio`共享完整只读NPY或校验已提交区间；`alignment_checkpoints`绑定区间PCM/文字/语言/模型参数，`word_evidence_reuse`扩展日语精确且唯一的实测单位复用。改字/歧义局部重算，30秒/8条/600字符限制、邻域及分片padding边界共同约束组；Qwen单队列驻留进程由运行上下文关闭，MFA/CTC仍真实运行且分别计时。编译缓存只写可写应用cache，不探测只读模型/运行环境。

上传与MOSI远端生命周期分开限额；回执任务ID先持久化，恢复先查已知状态。`FairRequestQueue`按endpoint/账号摘要共享本进程总额度，阶段轮转、队列128上限、限流收缩；直连DeepSeek可用较高预算，未知网关/CLI保留明确上限。`task_resources`按当前可用内存/进程树和前台状态分配独立预算；不在GUI枚举进程。收尾只做必要的边界/说话人映射和全片一致保存，不把时间重叠当作同人去重。更多约定与恢复边界见[ADR](../adr/2026-11-01-ready-shards-and-acoustic-receipts.md)和[验证计划](../exec-plans/completed/2026-11-01-long-media-pipeline.md)。
<!-- long-media-pipeline-architecture-20261101:end -->

<!-- lecture-overlap-fidelity-20261031:start -->
2026-10-31：同一说话人的长源段包含短源段时，最后一条 end 不代表整段结束。`recover_final_content` 现维护每段累计最大结束时间，用于分段、字幕归属、恢复边界和诊断事件；不会把后半句移到下一连续段。`_spread_on_source` 先完整核对源段到字幕的分配，失败不部分改时间；只有恢复确有需要时，重叠连通分量共享覆盖区间，按保留的源文字顺序估算显示时间，非重叠段仍用自身区间。原始源文/时间/词证据不改，数字/文字校验保持；估算回执不声称声学对齐。既有独立语气词省略继续按实际记录逐项核对。最终时间策略升为 `timing-v13-overlapping-source-turns`，不使上游成功缓存失效。[实际报告和包内验证](../../releases/daily-lecture-fidelity-20261031/README.zh-CN.md)。
<!-- lecture-overlap-fidelity-20261031:end -->

<!-- studio-range-surface-20261031:start -->
## 2026-10-31：I/O身份与时间分别归属（本机日常）

`range_payload`继续把窗口内字幕/词时间移动一次，证据保留自身时钟和收据偏移。`_attach_range_result`用job_id（缺失用结果工程id）的摘要命名任务身份，相同输入的重试仍独立；`_speaker_targets`不以重叠、邻近、同名或当前展示轨道推断同人。没有可信跨任务关联时保留每个原生标签的待确认名册。

Studio读取已命名id和名册，通过`ReplaceRangeCuesCommand`一次应用；撤销恢复名称记录、名册、字幕、证据和翻译，区间外保持。既有跨I/O字幕扩展到完整字幕的规则不变；数据schema不变，任务/映射写入现有generation_metadata。真实10段三标签→25条三标签的旧存档在worker写回变一人，修订回放及573条外区/保存/撤销通过；新模型请求0。见[决定](../adr/2026-10-31-range-speaker-task-identity.md)及[开放计划](../exec-plans/active/2026-10-31-studio-range-speakers-window-surface.md)。

相同原响应/缓存又在最终冻结EXE与原根启动器实际GUI中离线回放，真实Studio应用、保存、重开、撤销/重做均保留三个身份和573条外区；新供应商调用仍为0。[最终包与原入口回执](../../releases/daily-studio-surface-20261031/README.zh-CN.md)。
<!-- studio-range-surface-20261031:end -->

## 2026-10-30：用户选择、云端语言能力与返回文本分别记账

主页按 `currentData()` 保存源语言并冻结到 `RunOptions`/`RuntimeContext`，独立 worker 显式接收该任务的 `requested_language`，不得再从新建上下文的默认 auto 或后来全局设置推断。本次任务报告的非秘密设置摘要也保留源语言、字幕模式和翻译目标。

MOSI 的 `POST /v1/audio/transcriptions` 使用 Requests multipart；2026-10-30 核对的[官方参数](https://platform.mosi.cn/docs/reference/transcriptions/)没有指定语言字段，不能照搬其他厂商的 `language` 参数。主页说明该能力，`cloud_language_policy` 将用户选择与实际 request_language=null、automatic_only 分开。上传旁的 `submission-parameters.json` 仅存实际非秘密字段；原响应继续保留。每请求一条 `asr_language_receipt` 随原始行缓存保存：请求序号/范围、远端任务ID、原响应路径、服务商检测字段（缺失为null）及有界文字特征，绝不把用户选择或文字猜测冒充服务端检测。

主转写完成后、对齐前，`recognition/language_diagnostics.py` 每请求取至多6000字符，旧缓存最多抽样12个区域。仅足够长、语言特征明显且与明确选择冲突时，生成一条任务级 warning；保持原文、选择和有效结果，不自动重试或追加ASR/LLM。文字证据不能判断音频语言。确认音轨后可用支持所需语言的模型重识别受影响范围；校对、翻译或标签修改不能恢复不存在的英语转写。

非中文派生主稿、校对、断句与最终时间缓存区分实际采用的语言；音频/VAD不受源语言或翻译目标影响，MOSI不接受语言输入的原始响应也不添加虚假语言依赖。已有工程和schema保持。[本轮证据与验证](../exec-plans/completed/2026-10-30-english-italian-source-trace.md)。

## 2026-10-30：原句拥有正文，时间 token 只提供跨度

`recognition/transcript_fidelity` 按原始整句的精确字符内容映射时间片，合并同词内的子片时间；拉丁正文标点在语言判定之前也保留。不匹配时退回整句时间，不凭去空格结果任意合词。`correction_risk` 区分词边界、格式、一般拼写及高风险语义；中文严格保护保留，只有独立识别文本才计文字支持。校对缓存保存成功与保留状态，规则版本与实际内容语言进入签名；无变化和重复建议不产生网络重试。

翻译数量校验独立处理本地化千分位、中文单位、半分、时间及混合名称。失败候选仅保存最终译文及来源/规则摘要，可在规则升级后本地重验；定向请求携带具体错误和需保留数值。新工程使用短身份路径，写入失败保留完整双语检查点和真实字幕条数；恢复后的凭证持续传给完成状态刷新。`current_review` 仍按当前工程重算阅读速度/显示时长，历史保护拒绝和词库建议另列。[长期约定](../adr/2026-10-30-transcript-boundaries-and-terminal-recovery.md) · [实际验证](../exec-plans/completed/2026-10-29-multilingual-text-fidelity-and-recovery.md)。

## 2026-10-30：内容语言策略、原文跨度与当前问题身份

`subtitle_rules/segmentation_profiles.py`统一内容语言/地区、计量、长度、时长、速度、提示及策略版本。设置选项、固定约束、校验、本地回退、重新分句、译文显示说明和断句缓存引用同一配置；模型支持仍单独记录。手动选择/可靠任务语言优先，界面语言和翻译目标不能改变源语言。通用或未知语言保守处理，不借中文16字兜底。[决定](../adr/2026-10-30-shared-subtitle-language-policy.md)。

上游`transcript_fidelity`以服务商原句映射子词时间，不在子词间造空格。空格语言AI选合法词后位置，程序按原字符串切片；源跨度是Unicode codepoint，显示计量是字符簇，时间注明可靠词证据或源句内估算。不可分长词保留全文和原时间，局部超限提示；显示换行不生成新时间字幕。可选跨度进入缓存/工程元数据，原schema版本保持。只有真正依赖语言的grouped/grouped_local/final_timing失效，上游成功音频/原响应保留。

`recognition/current_review.py`以当前cue、处理身份、输入版本生成可定位问题；快读/短时从当前文本时间重新计算，词库召回缺口是可选建议，历史回退单列。`processing_recovery`保留稳定阶段身份及终态；找不到原文引用是已保护的无变化结果，结构缺失仍可执行重试。跨语言校对按正文风险，局部有效结果与失败分别持久化；空格语言结构截断最多一级拆分，不把断句策略更新当成校对请求量已经实测下降。原片与实窗证据见[修复记录](../reports/archive/2026-10-30-review-speaker-multilingual-repair.md)。

## 2026-10-29：按失败阶段恢复（已入范围恢复日常）

校对在删除填充词、最终分组和用户拆合后不能沿用裸数字下标。`processing_recovery` 由原任务身份/引用/时间恢复到证据，再捕获当前人工修改后的稳定字幕部分；新校对和断句回退保留处理ID，历史报告不重写。`stage_retry` 仅运行失败的文字校对、断句或翻译，继续使用成功上游；`stage_retry_commit` 在GUI核对输入版本、在副本构造并保存成功后发布结果和有效状态。部分成功单独保留；缺少身份的旧计数显式列为不可执行，进程中断记录可继续重试。完成页、任务列表和失败计数共用恢复结果，人工检查条目另计。任务还绑定工程对象与保存路径；切换或另存为后迟到结果和清理不得覆盖旧/新文件，完成回执始终重读原任务。缺工程的可选阶段失败不退回整段ASR。已入18fdb087日常。

真实四分半工程的已确认失败是原处理69的文字校对引用歧义，当前为segment67及6条字幕；8批断句均有完成记录。一次授权的DeepSeek Flash重试已返回通过，无需改字并保存副本，原件保持。第二项及独立断句失败尚无对应保存证据，不能由此宣称断句质量全片通过。[本轮记录](../exec-plans/active/2026-10-29-scope-transform-and-stage-retry.md) · [任务所有权](../adr/2026-10-29-scope-and-stage-recovery.md)。

## 2026-10-29：词库校对的保守建议与数量保护（源码）

已确认别名的TermResolver字面匹配也检查数量语境，避免把“属性减一”中的数值改成“减益”。校对页的本地近音、AI返回合并/入页以及全片统一写法共享`glossary/proposal_safety.py`，优先保留正确词库名称、正常语气词和缺乏证据的常用词；中文孤立单字不借相邻普通文字扩成词库建议，多字术语错一字的完整候选仍可保留。规则过滤提议，不全局清理原字幕字符。未确认的AI猜测不升级为真实词库条目；显式入库仍按既有用户确认流程。内置覆盖与用户映射沿用已有存储，词库快照的序列化格式未变。[来源、原例和验收限制](../exec-plans/completed/2026-10-29-proofread-audio-lexicon-batch.md)。

## 2026-10-29：独立译文步骤的有界并发（已进入性能日常）

识别后的`translate_runtime_cues`和工作台翻译对话框均将既有performance开关/配置传给`subtitle_translation.translate`，最多4路、40条/2400字符/3邻句；结果继续按稳定cue ID写入既有translation_records和render view。每线程client和每HTTP请求拥有私有回执，成功项不因兄弟失败重做；过期项目/正文/手改保护继续由原应用路径检查。临时限流由调用方有界Retry-After重试，不因一次429永久拒绝后批。未改识别schema或模型。

本段性能修订已在较新日常底适配进入d31019d6。收费测速来自前轮源码，冻结EXE仅验证本地HTTP固定响应经真实客户端；前轮收费测的是复用现成字幕的中文→English译文，不含识别/上传；同10062字符、1599条、40请求、DeepSeek Flash，串行118/121s、四路33/37s，无失败重试。不将结果推广成识别总流水线速度，也不把80条候选的语义疑点算作通过。[配置、成本和限制](../exec-plans/completed/2026-10-28-workbench-translation-performance.md)。

## 2026-10-28：分清总耗时、校对回退和时间锚检查

- 完成页的单个媒体用时来自 `process_media` 到工程交付后的墙钟，包含校对、断句、最终时间轴及保存；云端主力耗时要单独读对应 `stage_completed`。并行的 FireRed/VAD 不能与主力阶段相加。界面首次可编辑、首次绘制不等同于流水线结束，旧报告没有这两个 GUI 时间戳时保留未知。
- `subtitle_rules/timing.collect_review_items` 对整份声学 token 建一次区间索引，按源段取相交候选并保留原顺序；覆盖算法和检查内容不变。`final_review_timing` 记录这一子步骤的墙钟。无需缓存工程、cue 或可变时间轴。
- 校对只在引用原文唯一且精确时恢复错坐标，仍经重叠检查和本地更正安全裁决；未知/重复 ID、检查回执缺失和真实无效编辑继续拒绝。单条失败隔离时 `validation_failure` 记录字段或范围原因，不再只有笼统 `cue_validation_failed`；失败计数与请求重试次数分开。
- MOSI worker 的 `asr_phase_timing` 记录每个请求是否命中缓存、提交数、查询数、上传/提交墙钟、查询 HTTP 及轮询等待。服务商不公开实际计算时长时 `remote_processing_seconds=null`；不把查询间隔称为服务端计算时间。原有上传、并发、复用和重试规则不改。
- 词库近音建议从候选生成到结果接收均要求完整原词/规范词各有至少两个有效字符；完整别名命中的单字差异扩回真实词语范围。旧单音节候选不恢复；人称判断、口吃删除和手动替换沿用各自规则。已有日常工程的词库快照开关字段照实读取，关闭校正的条目不因旧读取器而重新启用。

测量与未验范围见[本轮计划](../exec-plans/completed/2026-10-28-proofread-performance-and-translation-srt.md)；源码验收不代表日常 EXE 已替换。

<!-- glossary-symbols-20261025:start -->
## 2026-10-25：术语可以写符号；自带词库可删除（16:28 换入日常）

- **保存**：`add_learned_mapping` / `edit_learned_mapping` 以前用 `clean_subtitle_text` 清理术语，中文模式会删 `《》（）·：:;,—~` 等，`漂泊者·男` 悄悄存成 `漂泊者男`。现在用 `glossary/glossary_input.clean_glossary_term`：只去首尾空白和零宽字符、连续空白与换行合成一个空格。AI / 联网核验写入（`persist_learned_mappings`）没改。
- **识别时保留**：中文清理规则搬到无依赖的 `subtitle_rules/chinese_punctuation.clean(text, keep=…)`；`clean_subtitle_text` 在中文分支传入本次任务快照（`RuntimeContext.glossary_snapshot`，`enable_domain_terms` 时）里「清理后会变样」的已确认规范词（`terminology.symbol_spellings_pattern`，按快照缓存），这些写法按 `TermResolver` 同样的匹配规则原样保留。英文 / 韩文 / 欧洲语言的清理本来就不删这些符号。没有带符号的术语时行为与以前一样。
- **读回术语**：`TermResolver` 给「符号在词语中间」的规范词（`symbol_free_spelling`：`漂泊者·男` → `漂泊者男`，`Re:Zero` → `ReZero`）加一个优先级低 1 的推断别名，所以 ASR / 清理后的写法会被改回带符号的术语；两端带符号的（`《鸣潮》`、`S.A.T.`）不推断，只按用户写的别名替换；用户写出的条目（含旧的无符号条目）总是优先，不算冲突。
- **自带词库删除**：以前 `protected_game_ids`（有词表或参考名的自带词库）不能删。现在都能从「⋯」或列表右键删除：删自有术语 + `hide_runtime_game_profile`，自带文件不动；「新建」→「恢复自带词库」调用 `unhide_runtime_game_profile` 并重跑 `migrate_user_verified_profile_terms`。删除提示只数用户自己加的已确认术语（`verification` 不是 `user_profile_migration` 的）。`glossary_catalog` 跳过已隐藏的自带词库——打开术语库会把自带资料里的用户核验条目迁回词库文件，以前删掉的自带词库（包括原本就能删的鹰角嘉年华）重开后会再出现。
<!-- glossary-symbols-20261025:end -->

<!-- home-audio-tracks-20261024 -->
## 2026-10-24：首頁整檔識別按所選音軌分別識別（10-24 14:44 換入日常）

- 首頁 `_start_run`（模型就緒檢查之後）→ `app/home_audio_tracks.begin`：佇列裡有兩條以上音軌的檔案逐個出工作台的 `AudioTrackPicker`（列與試聽來自不存檔的臨時工程），選擇以 `audio_stream_choice.request_json` 放進 `RunOptions.audio_streams_json`。沒有多音軌檔時直接往下走，選項為空字串。
- `service.run_media_queue` → `audio_stream_choice.expand_queue`：每條選中的音軌一個佇列項目，選擇放在 `RuntimeContext.audio_stream`（串流索引和選的時候不同就拒絕）。`media_identity_for_task` 把它放進 `selection`，所以 `media_cache_context` 的整個快取目錄與結果指紋都是每軌各自的；沒有選擇時 `selection` 照舊是 `{}`。
- 只有兩處從原檔讀聲音，都按選擇改：`cache.decode_audio_to_array(audio_stream=…)`（`-map 0:a:N`，按與第一條音訊串流的起點差補／裁開頭）與 `IncrementalASRPipeline(audio_stream=…)`（`0:a:N`，從第一條起點 + 塊起點 seek，缺的前段 `adelay` 補靜音，切塊快取鍵含串流）。其他步驟都吃統一音訊或由它寫出的檔案。
- 每軌報告按佇列序號分開，每軌工程在合併結果資料夾的 `audio-tracks/NN-trackN/`（辨識本來就不在素材旁寫 SRT／TXT）。`service._deliver_audio_streams` → `audio_lane_results.combine_stream_results`：先把每軌的素材時間字幕轉成工程時間（`ensure_independent_captions`），再用工作台的 `combine_lane_results` 合併；來源身份取自結果工程自己的音軌列。失敗／取消的音軌是獨立的 `MediaResult`（`audio_stream` = 序號）；重試只帶失敗的音軌，並以上次合併結果為底（`base_projects`）。
- 事件：`audio_streams_planned`、`audio_lane_started`、`audio_stream_selected`（含快取目錄與字幕路徑）、`audio_lane_finished`、`audio_streams_combined`／`audio_streams_combine_failed`。
- 計畫：[首頁整檔識別也能選音軌](../exec-plans/completed/2026-10-24-home-audio-track-choice.md)。

<!-- multi-audio-tracks-20261024 -->
## 2026-10-24：工作台按所選音軌分別識別，結果按來源合併（源碼，未打包）

- `recognition_input.capture_recognition_snapshot(project, path, lanes=rows)`：每條勾選的音軌一份 `audio_graph`／`sources`／`audio_source`／`fingerprint`（放在 `audio_lanes`），`lane_snapshots` 拆成獨立快照；`lane=row` 給「仅本地识别」用（只讀一條、照舊不替換）。沒有 `lanes` 時照舊是時間軸混音。
- `service.run_media_queue`：逐條 `prepare_recognition_input`（時間軸 WAV 快取鍵含串流），某條準備失敗不擋其他；同一佇列依序識別（本機模型會話共用、MOSS 批次預算照舊），每條寫自己的結果工程 `recognition-results/<job>/lanes/NN-<lane>/`；事件 `audio_lane_started`／`audio_lane_finished`／`audio_lanes_combined` 給進度與紀錄（Studio 晶片顯示「音轨 i/N · 名稱」）。多音軌時不把即時字幕流進開著的工程。
- `service._deliver_audio_lanes` → `recognition/audio_lane_results.combine_lane_results`：未選音軌的既有字幕原樣保留（沒有來源的舊字幕算主影片軌 A 軌的）；每條音軌的說話人 id 加 `<lane>-` 前綴、名稱「<音軌標題> · <原名>」，`studio_state["speaker_audio_sources"]` 記素材、序號、絕對索引與音軌；字幕 id、證據鍵、譯文、收據只在撞號時改名並一起改；`generation_metadata["audio_stream_recognition"]` 記每條結果與失敗原因。失敗或取消的音軌不動它原有的字幕，下次預選它重試。合併工程照常 stamp、committed reference、輸入來源身分；各音軌的工作工程不留在最近工程清單。
- 不改 Recognition 結果 schema；新資料只在 `studio_state`／`generation_metadata`。首頁拖入檔案的整檔識別沒有選音軌（見 Known issues）。
- 計畫：[多音軌匯入與識別選軌](../exec-plans/completed/2026-10-24-multi-audio-track-recognition.md)。

## 2026-10-23：识别结果「排查原因」（本地检查 + 可选 AI 分析，源码，未打包）

完成页和识别历史能说出一次任务**为什么**失败或结果不好，而不只是“字幕保真检查未通过”。只读任务报告，不改报告格式、不发请求（AI 分析除外，且只在用户点了之后）。

- **已知问题清单** `recognition/diagnosis_catalog.py`：每条 = 阶段、严重程度、标题、用户看到什么、原因、怎么做、软件里的入口（`ACTION_LABELS`）、修正情况；`supersedes` 让具体条目盖住泛泛的条目，`ai_only` 的历史问题只给 AI 当知识。`PIPELINE_OVERVIEW` 是给 AI 的流水线说明（含读报告的坑：失败任务 `review_items` 为空、语言在 `TASK_LANGUAGE` 事件、没填 Key 与关掉 AI 在报告里一样、报告不记版本）。新的用户回报查明后在这里加一条。
- **本地检查** `recognition/run_diagnosis.py`（`RunFacts` 把报告整理一次；`diagnose_run` 逐条运行、单条出错跳过、去重、排序：导致失败 > 影响结果 > 影响质量 > 建议，再按把握程度）和 `diagnosis_checks.py`（每条清单一个检查，依据写成 `events[名字] · 字段=值`）。纯 Python、无 Qt。失败而对不上任何条目时给「失败原因不在已知问题里」。
- **发给 AI 的内容** `recognition/diagnosis_prompt.py`：`report_digest` 只留状态、错误、模型与开关、各步、失败 / 回退事件（每种 ≤ 3 条）、待检查项分类与示例、本地检查结果；`digest_text` 用 `diagnostics_report.scrub` 去掉密钥、查询参数、邮箱、用户名，`strip_folders` 只留文件名；`build_request` 把清单里本次找到的问题写全、其余一行，整份请求按服务层的估法（UTF-8 字节 / 3）控制在 24,000 内（服务层对 `operation_kind="general"` 的上限是 32,768）。`plain_report` 生成可复制给开发者的排查报告。
- **界面** `app/run_diagnosis_dialog.py`：本地检查卡片（依据可展开、按钮走现有入口：AI 设置、在线识别设置、识别方案、三个模型选择、模型工坊、重试、恢复、AI 词库校对、工作台、检查更新、回报问题）；AI 分析用「字幕校对」那组服务（`provider_for_stage(settings, "polish")`，`stage="recognition_diagnosis"`，流式、可停止、按类别给失败提示）；没 Key 时给「设置 API Key…」（关掉 AI 设置后自动回到排查窗口）和「API Key 是什么？」。完成页结果卡上的 `CompletionDiagnosisHint` 写最可能的原因和“还发现”的其他原因，入口另在「更多操作 → 排查原因…」；识别历史详情有「排查原因」。
- 失败任务的 `MediaResult` 不带报告路径，完成页按 `<名字>__<任务号>_<序号>_字幕任务报告.json` 找回报告（`locate_task_report`，只用于排查）。
- 真实窗口检查：`scripts/verify_run_diagnosis_headed.py` → `acceptance/run_diagnosis_audit.py`（场景 `run-diagnosis`，本机假 DeepSeek）。计划与记录：[2026-10-23 识别结果排查原因](../exec-plans/completed/2026-10-23-recognition-diagnosis.md)。

## 2026-10-20：辨識與 AI 證據接入本機診斷包

既有 run-event、provider 與下載事件透過 `diagnostics.event_bridge` 保留任務、批次、技術統計及實際結果；完整提示詞／回應不進標準紀錄。grouping 的 JSON、邊界及語義檢查在真正函式返回／拋錯處記錄，失敗含受控規則分類與脫敏原因鏈，後續重試／本地回退沿同任務串接。沒有執行的驗證不能寫為成功；供應商未提供的用量與 request ID 不補造。保留中的上游任務可由回報包跨會話納入，見[診斷架構](diagnostics.md)。

## 2026-10-20 晚：词、字起点分歧的日语 CTC 修正

原片《日常》第8话的“スラマッパギー”在词级对齐被放到 13.493s，字级首次模型测量却是 12.773s。本机独立 CTC 和工作台音频图的实际重测都为 12.864s；原任务字幕切点 13.472s。音频快取和重新抽取的最大样值差仅 7.45e-9，原工程是未剪切的一对一时间映射。原任务的分句后处理契约确实拒绝了不合格结果并回退；此问题不是放行坏 JSON 造成的全局时钟偏移。

保留普通 80ms 一致性规则，仅对首字／首词都是直接模型测量、词后验低于 .3、字后验至少 .35、局部支持至少 .7、两者相差 300–1000ms 的记录，允许 CTC 与字起点相差不超过 120ms 且修正不超过 800ms。回执标记 aligner_char_conflict。该例外只联动同说话人原本相接的前句结束，真实跨说话人重叠保留；旧工程不在打开时自动修复，必须显式操作，并在同一次撤销中更新可追溯的首词高亮起点。

工作台的后台结果绑定工程实例、当前文字／时间／说话人以及正文 revision；已手改、撤销或切换工程的结果不写回。原始 ASR 证据保留，修正只写编辑记录。识别流程在最终对齐、停顿修正之后运行 CTC，且在 final_timing 缓存之外，因此既有缓存不能绕过新判断。这里的量测不是人工听审真值；原音片段与各层证据随本轮交付。

## 2026-10-20：AI断句接收、回退和缓存共用阶段契约

subtitle_rules/grouping_contract.py 固定本地输入快照与指纹，检查完整JSON、严格整数边界、无重复/遗漏的正文覆盖、时间和说话人归属；同时返回边界和文字但彼此矛盾时拒绝。原文恢复在私有候选中完成，整条结果验证通过才发布。过期/取消请求、缓存旧快照和无效本地缓存均不写回；失败走同一契约检查的本地回退，标为data_validated，不伪称AI验证通过。

请求、拆批、复核共用有限重试预算；已有用户模型选择保留，只在已有模型入口提示DeepSeek建议。该纯断句全文等值规则不能套到Studio人工改稿；工程只读一致性接口将旧字级对齐降为warning，保留句级正文/时间。上游合成错误回包与真实编辑/保存/导出的同一EXE回归已通过，真实模型质量和用户原始失败响应仍待验证。

具体变更和固定样本见[完成计划](../exec-plans/completed/2026-10-20-grouping-data-contract.md)；用户可用候选和剩余延迟问题见[诊断交付](../../releases/editor-diagnostics-20261020/README.zh-CN.md)。

## 2026-10-17：MOSS 修订已进入本机日常

2026-10-17 20:10 已换入 `daily-20261017-moss-long-audio`（0.7.5，未公开发布）。长录播先计算输入容量再自动分段，避免在分段前触发 131072 上限；失败时优先显示原始原因和处理建议，不再只看到一段状态 JSON。保留此前连续字效、动效页、翻译日志、模型/CTC等功能。 候选和日常的外部 worker、完成页与启动已验证；构建保持旧平铺布局和已验运行库。[检查与恢复](../exec-plans/completed/2026-10-17-moss-long-audio-daily.md)。

## 2026-10-17 超长录播先计数再分窗

`moss_worker.planning_prompt_length` 按锁定 processor 的 30 秒样本块、hop × 编码 stride 2 × merge 计算每块 ceil token 数，再复用 `_audio_span_ids` 与 tokenizer 计入时间标记和聊天模板。规划前不提取整段特征，避免超出 131072 时处理器先拒绝、永远到不了 `plan_windows`。实际特征只在 `generate_full_context` 处理每个窗口时提取，原上下文检查、输出预算、20 秒重叠和模型只载入一次不变。

反馈案例 207029589 样本算出 172545 输入 tokens；按报告剩余 5.146 GiB 显存规划 18 窗，真实处理器逐窗通过，短语音实际生成与原版相同。源码错误提示另增加明确的上下文超限分类；单 worker 补丁不包含 GUI 摘要修订。[完整证据](../exec-plans/completed/2026-10-17-moss-context-overflow-before-windowing.md)。

## 先读这段

这篇解释“录音怎样变成可编辑的字幕”。一个模型先写出文字，其他模型帮助定位字词的时间或提供另一份文字。软件比较它们的结果，再整理成字幕；原始结果要能找回，不能把参考文字当成已经确认的正确台词。

最近的两个关键约束：剪过的 FLV 使用与预览一致的素材参考；含邻句的原稿只作参考，不能整段覆盖当前句。当前模型入口已移除 DiariZen 和 VibeVoice，下面更早的接入记录按对应日期阅读。

本篇的实现细节供维护者定位代码。最新交付和未验条件看[当前状态](../PROJECT_STATE.md)，词义看[白话词表](../GLOSSARY.md)，找其他资料看[文档首页](../README.md)。

## 实现与历次调整

## 2026-10-19 Montreal Forced Aligner：中文、日语的实验字幕时间轴（源码，未打包）

设置值 `models.firered_asr_backend = "mfa_aligner"`（与 `mlx_qwen_aligner` 同样不改设置结构）。`run_firered_stage` 记下 `mfa_selected` 后按对齐器路径走：中文用 `transcribe_qwen_aligner_reference`（阶段名“MFA（实验）中文字词时间轴”、CPU、模型回执 `mfa_aligner`）；日语（含最终字幕再对齐 `align_final_cues`）同样经 `asr.run_qwen_aligner_worker`，它在任务快照选了 MFA 且每个任务都是 Chinese / Japanese 时交给 `recognition/mfa_aligner.run_aligner`；英语、韩语照旧 Qwen3-ForcedAligner，记 `timeline_backend_rerouted`（requested `mfa_aligner`）。日语 CTC 句首校正照常在之后运行。

`mfa_aligner_worker.py` 在 MFA 自己的 conda 环境里运行（GUI 不导入 MFA）：任务清单与 Qwen 对齐 worker 相同（协议 `mfa-aligner-units-v1`），把各窗口写成小语料（说话人取任务里的 `speaker` 或 `S01@…` 前缀，每 60 句一组以便多进程），`python -m montreal_forced_aligner align`（beam 100 / retry 400、官方 G2P 处理词典外的词），再把词层与音素层换回原文位置：普通话每个音节一个带声调的音素，词内音节数等于字数时给逐字时间；对不上的词按前后插值、标 `interpolated`，不提供切点；贴窗口边的边界标 `window_edge`。回执行字段与 Qwen 对齐器相同，所以 `aligner_tokens`、`cue_forced_alignment`、帧规整不用改；MFA 每句的质量分数另存 `mfa_quality`，不进 `stats`。MFA 的 fine-tune 阶段在 Windows 上崩溃（Kaldi 键顺序），不用。

**2026-10-22 逐字切分改为“词典 → 确定规则 → 整词”**（[计划](../exec-plans/completed/2026-10-22-mfa-reliable-cut-points.md)）：原先按带声调的韵母找音节，把 m 当韵尾、ŋ 当可能的声母，在 MFA 普通话词典的多字读音上切错 2.4%（“上午”“下面”各差一个辅音）。现在 `char_starts` 先用词典单字读音拆这个词的音素（声调不比，加上 `rules.yaml` 的音变；韵尾 n 在 i / y 前可写成 ɲ），拆法唯一才用；拆不了时只在确定的情况按音节结构切（ŋ、ɻ 只做韵尾，其他辅音除 n 外只做声母）；单独一个 n、n 后接介音、跨字的 ɲ 两可，整词保留，不给词内切点。词典检验 74,512 个多字读音：0 处切错，99.3% 能逐字切。每行回执多了 `mfa_raw`（MFA 原始词层、音素层，窗口毫秒）、`char_split`（每个多字词的切法或拒切理由），`stats` 多三项计数，`unit_policy` 改为 `mfa-words-v2`。对齐器（MFA 与 Qwen3）的完整回执由 `recognition/timing_evidence.py` 存进这份素材缓存的 `timing-evidence/`（`segments-<语言>-<对齐器>.json.gz`、`final_cues-…`），运行日志 `forced_alignment` 事件记下文件位置；识别本身不读这些文件。

**2026-10-22 中文也按最终字幕对齐**：中文任务的时间轴是对齐器（`mfa_aligner`、`qwen_aligner`、`mlx_qwen_aligner`，见 `cue_forced_alignment.chinese_final_alignment`）时，与日语等语言一样在最终字幕定稿后跑 `align_final_cues`（同说话人相邻字幕成段对齐），再做未实测切点的停顿吸附，工程里每条字幕有自己的 `cue-align:` 证据行。原因：分段对齐的结果在 `correction_safety` 三路仲裁中对 MOSS 主稿行被丢弃（`forced_alignment_window` 只给非 MOSS 主稿保留），中文此前只剩 MOSS 粗时间与按字均分。字幕显示时间仍不按实测改（中文没有日语 CTC 那一步）。繁體交付在对齐后逐字转换，`remap_whitespace_only` 按简繁归并比对，证据行的片段读交付文字、`cue_alignment.aligned_text` 留对齐时的文字；`evidence_row` 按对齐模型写 `primary_source` / `final_timing_owner`。

**2026-10-22 切点分级**（`recognition/boundary_grades.py`，策略 `boundary-grades-v1`）：`align_final_cues` 主对齐后，`second_opinion` 让另一个对齐器对同一批任务再对齐（主用 MFA → `run_qwen_aligner_worker(engine="qwen3")`；主用 Qwen3 且装了 MFA、中日文 → MFA），回执同样存进 `timing-evidence/`；失败或没装只记事件。`grade_final_cues` 对每条字幕的每个切点位置（句首 0、句尾 `len(text)`、两个内容字之间）分级：两边都是 `model` 且另一个对齐器在 50 ms 内（区间距离）或语音频带有清楚停顿（`SpeechBand.pause`，句首要停顿结束在起点、句尾要停顿开始在终点）→ `independent`；位置落在一个对齐片段里 → `whole`；其余（`cue_edge` / `window_edge` / 插值、两者不一致、无证据）→ `unreliable`，每行带 `reason`、`at_ms`、`second_ms`、`delta_ms`、`pause_ms`。结果放 `cue.forced_alignment["boundaries"]`，进工程证据行 `caption_arbitration.forced_alignment.boundaries`（另有 `second` 片段）；Studio 用 `caption_boundaries(project, cue)` 读，文字改过返回 `text_changed`。分级不改字幕时间。

**2026-10-22 时间流水账**（`recognition/timing_ledger.py`，格式 `2byteasr-timing-ledger-v1`）：流水线在断句结果存证（`grouped-before-final-timing`）之后建 `TimingLedger`，依次记 `grouped` → `final_timing`（显示规则：起点、阅读尾巴、帧对齐、补空隙；缓存命中时是上次的结果）→ `display_tails` → `final_cue_alignment` → `pause_snap` → `ctc_starts`（仅日语）→ `display_rules`，每步只记起止变了的字幕（改前、改后）和该步的完整回执，最后 `acoustic_spans` 把每条字幕的显示时间与首末片段的实测时间、依据、分级并排。文件 `timing-evidence/timing-ledger-<时间>-<任务号>.json.gz`，每个任务一份、不覆盖；运行日志 `timing_ledger` 事件记位置。停顿吸附与 CTC 只改标为 `cue_edge` 的片段（显示边缘的估算），模型实测的片段从不被改。

运行环境 `<运行库目录>\mfa`：`scripts/install_mfa_runtime.py` 由下载流程（`download_models.ps1 -Only mfa_aligner`，不走 uv 角色环境）调用；micromamba 2.9.0 来自 conda-forge 包，221 个包按 `scripts/mfa_runtime_win64.txt` 逐个下载（官方 → 中科大 → 南大，下载源选国内时镜像在前，按 md5 校验），再 `--offline` 组装；三个纯 Python 包按哈希装；pkuseg 两个模型按 SHA-256 装进 `share\pkuseg`，worker 设 `PKUSEG_HOME`。完成标志 `conda-meta/2byteasr-mfa-runtime.json`，安装中标志在旁边 `mfa.install-pending.json`；`mfa_aligner.runtime_python()` 看这两个。存储管理单列并可删除这个环境，卸载 MFA 卡同删日语模型、勾选时同删环境，“移到其他位置…”带着它走并检查（2026-10-19 下午，见 [packaging](packaging.md)）。模型：`dependencies.lock.json` 的 `mfa_aligner`（`MontrealCorpusTools/mandarin_mfa`）与随之下载的资源 `mfa_aligner_ja`（`japanese_mfa`），12 个文件各有 SHA-256；只有 Hugging Face，国内走 hf-mirror。就绪检查在示例音频上对齐一句中文、一句日语。

界面：工坊卡只在 Windows 显示（`platforms=("win32-x86_64",)`），权重在而环境不在时为“权重已安装 · 环境未就绪 / 安装 / 修复独立环境”；`recognition_choices.language_timeline` 对 MFA：中文、日语不改道（日语名“MFA（实验）”，装了 CTC 时“MFA（实验）+ 日语 CTC”），英语、韩语改道到 Qwen3；`unavailable_on_host` 非 Windows 时说“目前只能在 Windows 上运行”；首页时间轴卡在日语下仍显示 MFA 自己的标志、说明和语言。决定见 [ADR 0133](../adr/0133-mfa-experimental-timeline-conda-runtime.md)，实测与取舍见[计划](../exec-plans/active/2026-10-19-language-colors-and-word-aligners.md)。

## 2026-10-19 西、德、法、葡、意、俄任务语言（源码，未打包）

首页“字幕语言”与译文语言加 `es/de/fr/pt/it/ru`（`language_rules.EUROPEAN`，`is_european()`，`is_spaced()` 也包含它们）。路由与英语相同：`run_firered_stage` 的 `aligned` 表按 `european_text.ENGLISH_NAMES` 生成，Qwen3-ASR / 对齐器 / 最终字幕对齐都用 `qwen_language_name(task_language)`；FireRedASR2-LLM、两处中文词库、中文数字跳过。断句用 `english_segmentation.group_english[_with_ai](…, lexicon=european_text.lexicon(code))`：词表（冠词、介词、连词、助动词、主语代词、否定词、量词）决定哪里不能断、哪里优先断，`names_by_case` / `clause_final_auxiliaries` / `negation_after_verb` 表达德语、法语等的差异；词核与长度用 `european_text`（Unicode 字母，42 字符、俄语 39）。成片 `finalize_english_cues` 取该语言的 `Lexicon.rules`，事件 `word_cues_finalized`。自动识别：西里尔 ≥ 12 且过半为 `ru`；拉丁字母按 `_LATIN_MARKERS` 打分（`latin_language`），非英语须 ≥ 3 分且 ≥ 英语 1.3 倍。`CONTENT_CHAR_CLASS` 含 À–ɏ 与西里尔。翻译：`_WORD_SYSTEM_PROMPT`（来源 → 中文）、`_TARGET_RULES` 与 `_validate_foreign` 的俄语 / 拉丁目标分支。决定见 [ADR 0135](../adr/0135-european-languages-share-the-word-breaker.md)。

## 2026-10-19 韩语任务语言（源码，未打包）

首页“字幕语言”加韩语（`ko`），做法照英语（ADR 0114）：`language_rules` 的 `KO`、`is_korean()`、`is_spaced()`（英语或韩语）；自动识别 Hangul ≥ 6 且占 CJK 字母一半以上为韩语；`CONTENT_CHAR_CLASS` 含 Hangul。识别路由：Qwen3-ASR 以 Korean 运行、时间轴改走 Qwen3-ForcedAligner（Korean，`run_firered_stage` 的 `aligned` 表与 `timeline_backend_rerouted`），FireRedASR2-LLM 复核、两处中文词库替换、中文数字格式跳过；断句走 `subtitle_rules/korean_segmentation.group_korean[_with_ai]`（对齐器的词干 + 助词按字符并回整词取时间）；成片走 `finalize_english_cues`（韩语长度与读速）；最终字幕按当前文字再对齐（`align_final_cues(language="Korean")`）。文字规则在 `korean_text.py`：长度按 Netflix 韩语规范（一字 1，空格、拉丁字母、数字、标点 0.5；一行 ≤ 16；约 12 字/秒）。

韩语断句规则（本地与 AI 断句提示词一致）：只在空格处断；句末（. ? ! 或 -요、-니다、-죠、-다）> 逗号 > 连接词尾（-고、-지만、-는데、-서、-니까、-면、-면서）；不在辅助动词（먹어 봐、하고 있어、하지 않아、가고 싶어）和依存名词（할 수、먹을 것、갈 때、본 적）前断，不在冠形词 / 数量词（이、그런、몇、세）、안 / 못 之后断，不拆数字与量词。韩语校对规则：保持韩文、保留空格、不改敬语等级、只改有来源支持的识别错误（되/돼、안/않 等）。翻译：`_KO_SYSTEM_PROMPT`、`ko-zh-subtitle-v1`，校验拒绝原样返回韩文。工作台：合并加空格、质检按韩语长度读速、AI 智能断句只在空格处切；“添加标点”不给韩语行尾加句号。决定与限制见 [ADR 0134](../adr/0134-korean-task-language-and-word-based-line-breaking.md)。

## 2026-10-19 繁体中文字幕：交付前转换一次（源码，未打包）

首页“字幕语言”把中文分成简体中文 / 繁体中文。两者识别完全相同（`recognition_language` 都是 `zh`）；繁体中文另存 `subtitle_language.chinese_script = "zh-Hant"`，经 `RunOptions.chinese_script` → `RuntimeContext.chinese_script`。`pipeline_runtime.complete_media_run` 在 `normalize_delivered_cue_text` 之后、`translate_runtime_cues` 和建工程之前调用 `subtitle_rules.chinese_script.convert_delivered_cues`：任务语言是中文时把每条字幕转成繁体（运行记录 `chinese_script_converted` / `chinese_script_skipped`），工程 `generation_metadata.language.script` 记 `zh-Hans` / `zh-Hant`。

转换是本机查表：`locales/zh-Hant-subtitles.json`（`scripts/make_zh_hant_subtitles.py` 由 OpenCC `s2tw` 生成）每个位置取最长词组、否则逐字，只换字形不换用词，一字对一字。识别证据不改；`recognition/cue_word_alignment.content_positions` 用 `chinese_script.fold_map` 把同组简繁字折成同一比较键，繁体字幕照样对上简体字词时间，返回的字词显示字幕自己的字。决定与限制见 [ADR 0132](../adr/0132-traditional-chinese-subtitles-converted-at-delivery.md)。

同日下午（源码，未打包）：工作台“简繁”命令（`studio/studio_chinese_script.py`）把已有工程整体转成繁體或转回简体，一步撤销，并改写 `language.script`；繁→简用同一脚本从 OpenCC `tw2s` 生成的 `locales/zh-Hans-subtitles.json`（`chinese_script.to_simplified`）。`chinese_script.project_script` / `glossary_script` 读工程的字形；繁體工程里 `TermResolver(..., script="zh-Hant")` 按 `chinese_script.fold` 比对简体词条、建议写成繁體，近似检索读字幕的简体视图；`studio_qc.normalize_spoken_text` 折叠简繁，复核不再因字形不同把每条都标成分歧；新产生的文字经 `chinese_script.for_project` 转成繁體。识别时的词库替换不变。

## 2026-10-17 MOSS 失败原因先于状态日志（已进入本机日常）

`moss_firered_pipeline._read_moss_worker_payload` 非零退出或缺输出时，交给 `_moss_worker_failure`：先读 `execution.error/failure_stage`，再找完整 `MOSS_EVENT` 的 error，最后找 traceback 的异常行。只有取到原因后才限制摘要长度，避免从一条长 JSON 中间开始显示。明确 1455 归为 Windows 虚拟内存不足，明确 CUDA OOM 只说本次显存分配失败（不据此断定硬件不支持），缺依赖给运行环境提示；只有退出码/状态时原因未知。

新增诊断事件 `moss_worker_failure` 保留完整原因、阶段、退出码与日志尾，既有 `speaker-evidence/moss-full-context-worker.log` 和 `moss-full-context-raw.json` 继续由调度器在失败后保存。成功载荷仍走原 schema 校验，不改模型与缓存合同，不自动换模型。[验证与限制](../exec-plans/completed/2026-10-17-moss-worker-failure-reason.md)。

## 2026-10-18：语言决定早于中文时间轴的投机并行

`process_media` 的云端主力 + 本地 FireRed 提前并行仅允许 `normalize_language(runtime_context.requested_language) == "zh"`。日语、英语和自动语言任务先完成主力转写，经 `resolve_task_language` 写入 `runtime_context.task_language` 后才调用时间轴步骤。自动识别最终为中文仍走原中文步骤，只是不提前启动；日英仍用 Qwen3-ForcedAligner、日语按开关追加 CTC。FireRedVAD 独立负责人声区间，不受此限制。

这是执行层约束，首页显示的实际模型及存储的中文后端不变。此前语言上下文为空时启动 FireRed，日语的重复解码甚至会耗尽 CTC 可对齐步数，之后才改道。[复现与源码验证](../exec-plans/active/2026-10-18-language-bilingual-export-sync.md)。

## 2026-10-18 时间轴模型名按字幕语言统一

`recognition/recognition_choices.language_timeline(timeline, spoken, settings)` 是唯一规则：首页「字幕语言」为日语 / 英语且时间轴没关时，时间轴阶段实际运行 Qwen3-ForcedAligner（与 `moss_firered_pipeline.run_firered_stage` 的改道和 `timeline_backend_rerouted` 一致），日语再看 CTC 开关与模型是否已装；返回首页卡用的名称、是否改道（`rerouted`）、是否带 CTC。`spoken_language(settings)` 读 `subtitle_language.recognition_language`。

调用方：首页卡（`app/ui._refresh_asr_summary`，改道时用 `RecognitionRoleCard.set_note` 在说明行写所选模型只用于中文）；首页选择弹窗（`ModelPickerPanel` 的“当前：”与说明条 `workshopLanguageNote`）；模型工坊（`_model_state` 外层的 `_spoken_timeline_state`：中文时间轴模型为 `language_unused`，按钮“日语时不使用 / 英语时不使用”且不可点；存的是中文时间轴模型时 Qwen3 对齐卡为 `selected`，点「取消使用」关闭时间轴）；开始前摘要（`run_disclosure` 写实际对齐模型并加一条说明）。`_compute_model_state` 不变。存下的 `firered_asr_backend` 不改，切回中文仍用原选择。工坊刷新签名包含字幕语言。

## 2026-10-17 模型选择的平台与 CTC 依赖

`local_models/model_workshop.model_platform_available` 统一检查卡片的显式平台声明：Windows 的工坊与首页选择器隐藏 MLX 模型，`app/ui.populate_available_asr_choices` 同样过滤高级下拉，安装目录不能绕过平台限制。

日语 CTC 保持句首校正附加步骤，仍使用 `switches.use_ja_ctc_aligner`，不新增后端或设置字段。工坊的有效状态还检查 `firered_asr_backend != off`；关闭时间轴时点击 CTC 使用，必须先有可用的 Qwen3 对齐，再经既有 `backend_requested` 信号启用它。保存成功后切换 CTC 并发出 `auto_stage_changed`，主页即时刷新模型名与语言提示；取消 CTC 不关闭主时间轴。整个时间轴关闭时提示明确说不运行，与识别管线的对齐/CTC 执行条件一致。

2026-10-17 18:43 已换入日常 `daily-20261017-timeline-ctc`（版本仍为 0.7.5，未公开发布）。源码规则见[修复计划](../exec-plans/completed/2026-10-17-timeline-model-platform-ctc.md)，EXE 与换入证据见[打包计划](../exec-plans/completed/2026-10-17-daily-timeline-models.md)。

## 2026-10-16 中文副词「十分」不算数字（源码，未打包）

- **判断**（`subtitle_rules/number_fidelity._adverb_shifen_spans`）：「十」前面不是数字字的 `十分`，只有前面是打分的词（`SHIFEN_SCORE_PREFIX`）、后面是 钟/制/以上/以下/左右（`SHIFEN_NUMBER_SUFFIX`），或前后都是句子边界（`CLAUSE_EDGE`，空格不算）时才是数字；其余是副词。副词的位置并进 `_protected_spans`，所以 `numeric_events`（格式化、`numeric_event_values`、`numeric_unsafe_cut_offsets`、`correction_safety` 的数字核对）和 `restore_source_number_style`（把 AI 写成 `10分` 的副词改回）用同一个判断。
- `RULE_VERSION` 升为 `numeric-events-conservative-v3`；`mapped_content_timeline` 对所有 `numeric-events-conservative-` 回执直接返回 None，旧的源文映射只留给 v1 回执。
- 测试 `tests/test_conservative_numbers.py`（副词、分数、分钟三类）。见[计划](../exec-plans/completed/2026-10-16-chinese-shifen-adverb.md)。

## 2026-10-16 日语任务的数字改写与改写后的字级时间（源码，未打包）

- **AI 校对收尾**（`subtitle_rules/polishing.polish_subtitles`）：`number_fidelity.format_segment` 只在中文任务运行；`language_rules.is_japanese()` / `is_english()` 为真时跳过，与 `text_rules` 的本地文字规则、ADR 0105 一致。原来日语任务在这一步被改成 `10000倍`、`10分`（`十分`“足够”）。
- **改写后的字级时间**：`number_fidelity.mapped_content_timeline` 计字改用 `language_rules.CONTENT_CHAR_CLASS`（含假名），与 `text_rules.content_only` 相同；原来只算汉字和 ASCII，日语句子的假名没有时间，`segmentation.locally_repair_resegmented_cue` 因字数与时间数不同报错。
- 测试 `tests/test_japanese_number_timing.py`（用户日志里的三句）。见[计划](../exec-plans/completed/2026-10-16-japanese-number-timing.md)。

## 2026-10-23 最后核对认得单字护栏省略的语气词（10-23 15:51 换入日常）

- `cue_cleanup.apply_isolated_single_character_rules_safely(cues, omitted=None)`：护栏成功时，把它省略的条（`resolve_isolated_single_character_cues` 的 `omitted_ids`，取省略前的副本和时间）追加进 `omitted`；回滚时什么都不加。`pipeline_runtime.finalize_cues` 把这个列表传给 `recover_final_content(..., omitted=)`。
- `subtitle_fidelity.recover_final_content`：一段的正文或数字和原文不同时，先看这一段的已记录省略（按 `turn_of` 归段）。`_restores_recorded_omissions` 要求：每条字幕读出的数字与原文相同；原文去掉这些字（按时间顺序、每条恰好一次）后与字幕逐字相同；每处去掉的位置左边的字幕不晚于省略那条开始、右边的字幕不早于它结束（容差 0.05 秒）。满足就照常通过，记 `final_content_recorded_omissions`；否则照旧依次用断句阶段字幕、本地重建、按字数摊开，仍不合格就整份失败。
- 以前这里不知道有省略，每次省略都让所在的整段被换掉（语气词回来），重建不合格时整份失败（第二位用户 `S00 0.000s`）。测试 `tests/test_filler_omission_fidelity.py`（用户日志回放用私有 `tests/data/`，公开源码里跳过）。见[计划](../exec-plans/completed/2026-10-23-filler-omission-fidelity.md)。

## 2026-10-23 “字幕保真检查未通过”：每条字幕的数字检查与硬切延长；整段识别的相邻段重叠（源码，未打包）

- **每条字幕的数字**（`segmentation.locally_repair_resegmented_cue` 里的 `line_keeps_numbers`）：一条字幕读出的数字（`numeric_event_values`）必须等于整句里落在这一条范围内的数字事件（`numeric_events` 带原文位置），且没有数字事件跨过这一条的边界。动态规划跳过不满足的条；硬切每一刀还要求剩下部分合成一条也满足（`cut_keeps_numbers`）。上面 10-16 的单刀禁切点照旧保留，它一次只看一刀，`我们｜两｜波` 两刀各自都过。
- **硬切延长**：凡是放得下（5 秒内）的切点都会拆数字时，往后延到最近一个不拆数字的切点；这一条显示时间仍截在 `start + MAX_SUBTITLE_SECONDS`。
- **相邻段重叠**：`incremental_asr.split_chunk_overlaps(rows, keys=, margin=)` 把相邻两行的重叠从中间分开（两边各留至少 `margin`），文字不动。增量识别的行（毫秒，默认参数）在转主稿段时用（任务记录 `incremental_chunk_overlap_split`）；增量识别失败、回退整段 SenseVoice / Fun-ASR Nano 时，`process_media` 在拿到主稿行（含缓存命中）之后用秒数版本分开（`primary_chunk_overlap_split`），缓存里仍是原始行。整段路线一块一行，行的起止就是 `build_qwen_asr_chunks` 带 0.2 秒外侧余量的块起止，相隔不到 0.4 秒的两个人声区间分在两块时就会重叠。Whisper Turbo、本地 Qwen3-ASR 的整段行带逐字时间，不经过这一步。
- **没有字的块**：SenseVoice / Fun-ASR Nano 每一小段都答了、清掉 `<|…|>` 标签后都没有字时，进程内路线（`transcribe_funasr_reference`）和打包程序的子进程路线（`_transcribe_funasr_worker`）都抛 `asr.NoRecognizedTextError`（`RuntimeError` 子类，文字各自不变）；增量识别的 `recognize_incremental` 按类型把它当成空块（返回 `[]`），整段识别照旧失败。`sensevoice_worker.py` 不再因为全部原始文字为空而退出，结果照常写回由宿主判断；子进程交回的结果条数少于送进去的仍是普通失败。
- 测试 `tests/test_number_safe_cuts.py`、`tests/test_incremental_chunk_overlap.py`（含走真实 `process_media` 的回退路线；用户日志回放用私有 `tests/data/`，公开源码里跳过）。见[计划](../exec-plans/completed/2026-10-23-fidelity-lone-numeral-and-whole-file-overlap.md)。

## 2026-10-16 不开 AI 断句时“字幕保真检查未通过”：数字安全切点与格式化后的字级时间（源码，未打包）

- **最后核对**（`subtitle_rules/subtitle_fidelity.recover_final_content`，未改）：按连续发言比较成片字幕与源段，正文与“每条字幕读出的数字”（`number_fidelity.numeric_event_values`）都要一致；不一致时依次用断句阶段字幕、`timing.build_local_source_cues` 重建，仍不合格就让整个文件失败。
- **数字安全切点**：`number_fidelity.numeric_unsafe_cut_offsets(text, window=8)` 返回切开后两边读出的数字与不切时不同的内容偏移（`content_exact` 下标，与断句器一致），在切点两侧各 8 个字的窗口里判断。`segmentation.locally_repair_resegmented_cue` 把它并进禁切点（调用方的强制切点仍优先），硬切兜底落在这些位置时往前挪到最近的可切处。
- **格式化后的字级时间**：`number_fidelity.mapped_content_timeline` 在段落的词时间只有一个跨度、却有多个字时返回 None（数字格式化回执里是 `segment-only-no-word-alignment`），`segmentation_alignment.segment_content_timeline` 与 `subtitle_fidelity.aligned_boundary_time` 随之改用 FireRed 逐字时间；原来每个字都拿到整段时长（6 秒以上），断句只能切出 5 秒的单字。
- 测试 `tests/test_number_safe_cuts.py`；合成重现 `tmp/fidelity-ja-probe/fuzz_recover.py`、真实识别 `tmp/number-safe-cuts/real_zh_no_ai.py`。见[计划](../exec-plans/completed/2026-10-16-number-safe-cuts.md)。

## 2026-10-16 首页「匹配文稿」失败时留下原因（用户反馈：英文匹配点了没反应；源码，未打包）

- **原来的问题**：对话框的 `failed()` 写上“匹配没有完成：…”后马上调用 `refresh()`，而 `refresh()` 在模型就绪时把状态栏设成空字符串，所以任何失败都只剩「开始匹配」又能点，像没反应。0.7.3 发布版相同。
- **现在**：`state['error']` 保存（一句原因，完整错误），`refresh()` 在没有任务时显示它，改文稿、语言、素材或重新开始时才清掉；失败后出现「复制错误详情」（`homeScriptMatchCopyError`），复制含调用栈的完整错误。`ScriptMatchJob.failed` 改为 `Signal(str, str)`。`failure_text(exc)`：`ScriptMatchError` 原样；`asr.windows_commit_limit_error` 认出的内存/页面文件不足给出照做的说明；`<模型> worker failed (exit N)` 的整段日志只取最后一行错误（去掉 `[2BYTEASR_` 事件行），写成“<模型> 运行失败：…”；其余取第一行（最多 300 字）。
- 测试 `tests/test_home_script_match_failure.py`；引擎与匹配算法没改。

## 2026-10-15（夜）AI 校对按上下文改他/她/它；匹配文稿支持日语、英语（源码，未打包）

- **他/她/它**：三个字同音，ASR 只能猜，原来的提示词还要求“保留代词”，安全门对单字改写一律 `ambiguous_single_character`，多字里只差一字又要两路 ASR 精确支持，所以 AI 校对改不了人称。现在中文任务的提示词附加 `polishing.PRONOUN_GENDER_RULE`（按指代对象、称谓与邻句判断，明确时只改代词本身、`type=pronoun_gender`），回复格式的 `type` 允许 `pronoun_gender`；`correction_safety.apply_correction_edits` 对“只在真正人称处把他/她/它互换”的补丁（`pronouns.pronoun_swap_in_context`）直接采纳，记 `rule_id=pronoun_gender_context`，其余改字规则不变。提示词版本 `correction-edits-v14-pronoun-gender`，旧的校对缓存不复用。工作台 AI 词库校对页把这类建议的理由写成“AI 按上下文判断人称”。
- **匹配文稿的语言**：对齐键整串做 NFKC（全角/半角、半角浊音合并）并把片假名折成平假名；日语汉字按原字比较（中文仍按拼音容忍同音）。`match_script(..., language=)`；工作台按工程语言（没有就看文稿文字）。首页对话框可选“自动判断 / 中文 / 日语 / 英语”：中文沿用 FireRedASR2-AED；日语、英语用本地 Qwen3-ASR 1.7B 按语音窗口听写（`_transcribe_qwen_worker`，`language_scope` 指定语言），再由 Qwen3-ForcedAligner 0.6B（`transcribe_qwen_aligner_reference`）给出字词时间，非模型实测的边界只用来放句、不当字级时间。工程 `generation_metadata.language` 写实际语言。Mac（MLX）上的日语/英语路线没有接。

## 2026-10-15 在线 API 步骤的实时进度与 Token 用量（源码，未打包）

用户反馈：AI 校对、在线识别等步骤要等整步结束才看到结果，时间一长像卡住；也没有记录输入/输出 Token。现在每批开始/返回、重试、云端任务的上传/排队/处理都会实时显示，每次调用记录服务商返回的用量。

- **用量的唯一出口**：`twobyteasr/providers/api_usage.py`。`normalize_usage` 只取服务商返回的数字（OpenAI/DeepSeek/百炼兼容模式的 `prompt_tokens`、`completion_tokens`、`prompt_tokens_details.cached_tokens` / `prompt_cache_hit_tokens`、`completion_tokens_details.reasoning_tokens`；Responses 的 `input_tokens`/`output_tokens`；按时长计费的 `seconds`/`duration` 记为音频秒数）；没有就是“未返回用量”，不按字数估算。`record_api_call` 记运行事件 `api_usage`（stage、provider、model、request_mode、reported 与各数值），一次“调用”是服务商回应了（HTTP 200）的一次请求。
- **在哪里记**：`llm_adapter.post_chat_completion`（解析 JSON 后）、`post_chat_completion_stream` 与 `post_responses` 流式（`finally` 中按 HTTP 200）、`audited_bounded_request`（断句等有界传输，用量来自 `asr_http_transport` 写入的 `diag['usage']`）、`post_responses` 非流式；在线识别：`asr.call_qwen_asr_api`（分块）、`qwen31_asr.flash`（最后一个 SSE 包的 usage）、`cloud_asr_jobs.filetrans`（任务成功那次查询的 usage）、`mosi_asr._chunk`（成功结果里的 usage）。在线识别在子进程里记 `stage="asr"`，`cloud_api_worker` 按请求改成 `asr_primary` / `asr_review` 并转发（同时转发 `asr_request_retry`、`asr_retry_sweep`）。
- **流式要用量**：`post_chat_completion_stream` 默认带 `stream_options: {"include_usage": true}`；端点以 400/422 拒绝这个参数时去掉它重发一次（记 `llm_stream_usage_option_rejected`），并按“服务商 + 地址”记住。
- **进度事件**：`polishing` / `grouping` 每批开始记 `cloud_batch_started`，返回后记 `cloud_batch_preview`（这批的文字，校对带“有修改/保留原文”状态）；原有 `llm_request_retry` 现在进界面。`recognition_translation` 记 `subtitle_translation_progress`（已翻译/总条数）。分块在线识别补扫成功的块马上发临时转写；Flash 与 MOSS Pro 每段完成即发 `cue_delta`；Filetrans 与 MOSS Pro 上传时按实际送出的字节发 `asr_progress(state="uploading", uploaded_bytes, upload_bytes_total)`（每秒最多两次）。
- **进度页**：`ui._handle_event` 按步骤累计 `UsageTotals`（在线识别主转写算第 2 步，其余算当时最新的步骤）与整个任务的合计。用量单独一行放在当前步骤卡下方（`stage_usage_label`，“本步用量：…”“任务累计：…”，结束后“API 用量：…”，可换行）；放进右侧数据格时长数字把标题挤成一字一行，所以不放那里。数据格对在线 API 步骤最多 6 格（已完成批次、正在处理、最近活动；云端任务为云端阶段、已上传 MB、最近回应；有重试时加“重试”），其余步骤仍 4 格；云端阶段由 `progress_model.cloud_job_phase` / `upload_progress` 说成短词。在线识别步骤标题改为“在线服务正在识别文字 / 复核文字”，服务与模型名放在标题下一行，处理记录名“在线识别文字 / 在线复核文字”（原来整串标签作标题要折 8 行）。步骤结束的处理记录行带本步用量；“最新识别内容”每批返回就显示，整步结束后仍换成经过本地规则的最终文字。
- **报告**：`reporting.record_media_event` 给每条 `api_usage` 标上当时运行的步骤（`asr_primary` 优先记在第 2 步）；`finish_media_report` 写 `api_usage`（合计、`steps`、`api_stages`、`models`），文字报告多一节“API 用量”。识别结果 schema、工程格式、settings 都没改。
- **不做**：不估算费用（没有可靠的按模型单价来源，见计划）。

## 2026-10-14（下午）首页「匹配文稿」；日语 CTC 开关；日语/英语推荐方案（日常 r10；决定 0116）

- 首页「匹配文稿」（`home_script_match.py`）：解码音频 → `moss_firered_pipeline.detect_lightweight_vad`（能量 VAD，无模型）→ `asr._transcribe_firered_worker`（FireRed 字级时间，窗口重叠已去重）→ `match_script(..., speech_regions_ms=...)`：句首/句尾若落在被并进相邻字的停顿里，收回到人声区间，不越过本句首尾字 → `project_from_runtime_cues` 保存到 `recognition_project_path`，FireRed 段落作为 `firered:N` 证据行。不经过 `service.run_media_queue`，所以没有识别报告与记录。
- 首页「字幕时间轴」卡与语言提示（2026-10-14 晚上）：日语 / 英语且时间轴没有关闭时显示实际运行的 Qwen3 对齐（日语且 CTC 已安装并开着时为“Qwen3 对齐 + 日语 CTC”），就绪状态按 Qwen3 对齐模型判断；中文 / 自动仍显示所选后端。
- 日语 CTC 句首校正：`switches.use_ja_ctc_aligner`（默认开）。`ctc_alignment.apply_to_runtime_cues` 在关闭时记 `skipped=disabled_by_user` 并跳过；工作台右键的手动 CTC 校正不受影响。
- `recognition_plans`：`japanese`（moss + qwen_aligner + local，语言 ja，同时打开 CTC）与 `english`（同后端，语言 en）。`matching_plan` 多了语言参数：语言方案只在对应语言下匹配，中文用同样后端显示“自定义”。


## 2026-10-14 录音文件识别的上传方式；云端时间按实测粒度保存（源码，未打包；决定 0112）

**以前**：百炼与 Qwen Cloud 录音文件识别默认用服务商临时上传（官方写明“请勿用于生产环境”）。服务商的多字词在工程证据里被按字均分；只回句段或整段范围的服务（Flash、Spark、OpenAI 兼容）以及 MLX 的 VAD 窗口，均分的字被当成实测；Qwen-Audio-3.1 的 `speaker_id` 0 被当成“无说话人”。

**现在**：
- 上传方式（`api_setup_catalog.resolve_upload_mode`）：`own_oss` / `provider_temporary`（只来自用户明确选择）/ `missing`（`auto` 且 OSS 不完整）。`missing` 时 `recognition_choices.cloud_asr_readiness` 返回不可开始，云端 worker（`cloud_api_worker.filetrans_storage`）也在上传前抛出带 `upload_route_missing` 的服务商问题；执行前摘要与设置对话框的“音频上传方式”检查同一规则。设置键与取值不变。
- 实测粒度：`moss_firered_pipeline.build_alternate_primary_segments` 在服务商词或对齐器词与文字一致且有多字单位时，把整词写进 `caption_arbitration.word_timing = {basis: provider_words | aligner_words, measured_words}`；`studio_project.create_studio_outputs` 用它作为证据 `words`（整词，`measured_words` 不重复存，只记 `measured_word_count`），`cue_word_alignment` 按“多字单位不可切”处理。只有行范围的结果（`native_sentence` 或 `spread`）且没有 FireRed 证据时标 `uniform_display_estimate`（`source` = `api_sentence_bounds` / `row_bounds` / `vad_window_bounds`）；`vad_window` 不再算原生句段时间。
- `asr._api_transcription_rows`：说话人匹配改用 `_normalize_speaker_id(...) is not None`；非原生服务的行写 `timing_precision`（`word` / `segment` / `request`）。
- MOSS Pro：`mosi_asr.plan_ranges`（2026-10-24 起）25 分钟以内一段，更长的分成每段不超过 22.5 分钟的等份，切点在目标前后 2 分钟内选平滑后能量最低的一秒（相对值，不靠固定静音阈值），任何一段不超过「一份 + 2 分钟」、首尾相接。`transcribe` 按顺序一次上传一段、最多 `PARALLEL_REQUESTS`（3）段同时在 MOSI，结果在后台线程等；出错后不再交新的段，已交的等完留结果再报第一个错；提交时 429 等 `RATE_LIMIT_RETRY_SECONDS` 再交。旧切法的缓存（`_request_ranges`）：已完成与在途的段照旧、失败段要确认才按新切法再切；请求目录按起止样本找（`_request_dir`）。进度由 `_Board` 汇总成一张图（`active_requests`、已完成数、最久等待、上传中那段）。原因：一位用户 40 分钟的一段 MOSI 每次 864 秒、切成两半 98 / 168 秒；按新切法整集 96 分钟 286 秒（旧 1,139 秒）。以前（10-14 起）按 55 分钟目标 ±4 分钟切、一段一段先后交。`cloud_api_worker` 把 `restart_terminal` 传给 MOSS Pro，“提交是否受理不明”的段在用户确认后归档旧状态再提交。
- `cloud_asr_jobs.validate_filetrans_result` 接受零长度句/词，倒序与越界仍拒绝。

**检查**：`tests/test_no_cuda_round2.py`（11）、`tests/test_api_setup_guide.py`（14）、`tests/test_qwen_cloud_filetrans.py`（26）、`tests/test_no_cuda_cloud_asr.py`（33）；真实窗口 `scripts/verify_api_setup_headed.py`（23）、`scripts/verify_cloud_only_headed.py`（32，含 `--align` 32）。

## 2026-10-13（夜）Qwen Cloud 官方 API；录音文件识别默认用服务商暂存上传（2026-10-14 已由上一节取代）；可读的服务商错误（源码，未打包）

**以前**：百炼录音文件识别要求用户自己开 OSS 存储桶和 RAM AccessKey；服务商错误一律变成 `Filetrans提交HTTP 401`，真正原因在被截断的日志尾部；远端失败、查不到或提交不确定的任务永远卡住。没有 Qwen 官方国际站（Qwen Cloud）的入口。

**现在**：
- 新服务商 `qwen_cloud_filetrans`（`api_setup_catalog.py`、`api_endpoints.QWEN_CLOUD_HOSTS`）：`https://maas.qwencloudapi.com/api/v1`（新加坡），按量付费 Key `sk-ws-`（旧 `sk-`），模型 `qwen-audio-3.1-asr-flash-filetrans`（推荐，说话人 ✓、字/词时间）与 Qwen3-ASR-Flash。Token Plan Key `sk-sp-` 在本机格式检查就拒绝（不能做录音文件识别）。与百炼分开保存 Key，不互相回退。
- 暂存上传（`dashscope_service.DashScopeTemporaryStorage`）：`GET /api/v1/uploads?action=getPolicy&model=…` 取签名，再按官方表单字段顺序上传 16 kHz 单声道 WAV，得到 `oss://` 地址（48 小时）；提交与查询带 `X-DashScope-OssResourceResolve: enable`。对象超过 40 小时未提交会重新上传。`cloud_api_worker.filetrans_storage` 按 `catalog.resolve_upload_mode` 选择：Qwen Cloud 一律暂存；百炼 `filetrans_upload=auto` 且已有 Bucket 与 AccessKey 时沿用自备 OSS，否则暂存。
- 错误对照（`dashscope_service.explain`）：把状态码与服务商错误码分成网络、Key、Token Plan Key、余额、付款信息、仅免费额度、权限、模型、服务未开通、限流、文件读取、服务器、未知，每类给原因、处理办法与官方链接。worker 失败时先输出 `[2BYTEASR_API_ERROR] {json}`，`asr.py` 把它放在错误首行，完成页“修正设置”直接打开对应服务商的设置引导。
- 任务续查：已提交的任务永不自动重提。远端失败、查不到、提交不确定时，只有完成页重试且用户确认“可能再次计费”，才在本次运行设 `cloud_resubmit_confirmed`，worker 收到 `restart_terminal` 后归档旧任务记录（`previous-task-*.json`）再提交一次；确认不带到下一次。
- MOSS Pro 失败原因与等待（2026-10-23）：`mosi_asr.poll` 把 MOSI 的 `error`（对象或字符串）整理成一句存为 `remote_reason`，异常与 `remote_detail` 写明哪一段（`segment_label`：第 2 / 2 段（起–止））、任务编号和原因（没有就说“没有说明原因”）；已存的 FAILED / UNKNOWN 状态再运行时同样写明。`cloud_api_worker` 把它接在可重交说明后面，所以完成页、重试确认框和排查报告证据都看得到。每次查询经进度回调的第四个参数报 `remote_waited_seconds`（从原始提交算起，续查也接着算）与 `request_audio_seconds`；进度卡显示「当前分段」「本段已等 / 云端已等」，超过 `progress_model.cloud_wait_limit`（10 分钟或本段音频长度的 30%，取大）时提示可以继续等或安全取消。worker 已转交的 `[2BYTEASR_API] ` 行不再进失败文字。
- MOSS Pro 句段时间（2026-10-25，源码分支 `claude/mosi-timing-20261025`）：`poll` 的 `validate_result` 只查结果形状，MOSI 的原始结果照存 `result.json`。逐句的时间由 `usable_segments(payload, 这一段的秒数)` 在 `transcribe.finish` 里处理：结尾超出这段音频的截到结尾（超出 1 秒以上才算改动），开始就在音频之外、起止颠倒或没有时间的句子去掉，不挪位置；一句能用的都没有时仍报 `invalid_timing`。有改动时写这一段的 `timing-repair.json`（计数与最多 5 个例子）并记事件 `cloud_asr_timing_repaired`（只有计数，没有字幕文字；`cloud_api_worker` 放行），排查条目 `cloud_asr_timing_repaired`；0.8.4 的旧报错归 `cloud_asr_timing_rejected`。百炼 / Qwen Cloud 录音文件识别（`validate_filetrans_result`）仍是一句越界就整段失败。
- 设置检查分级（`cloud_api_test.LEVELS`）：设置格式（本机）/ 服务可以连线 / 认证成功 / 指定模型可用 / 音频上传方式 / 实际短音频识别 / 时间 / 说话人；Qwen Cloud 没有原生模型列表，用 `/compatible-mode/v1/models`。只有“实际短音频识别”需要用户点击并说明会上传与计费。

**检查**：`tests/test_qwen_cloud_filetrans.py`（26，本机假服务器，含暂存上传表单、`oss://` 解析头、错误分类、重提确认）、`tests/test_api_setup_guide.py`（12）；真实窗口离线检查教程链接、Token Plan Key 提示与“连不上”说明。**未做**：真实 Qwen Cloud 与百炼调用（本机没有账号与 Key）。决定见 [0111](../adr/0111-onboarding-display-punctuation-shortcut-registry-mcp-connection.md)。

## 2026-10-13（夜）MOSS 长音频：先算容量，放不下就分成几个大窗口（源码，未打包）

**以前**：MOSS 不论多长都整段一次生成。用户 2 小时 23 分的直播：输入 114,384 tokens（上下文上限 131,072），预分配 KV 缓存 14.0 GiB，16 GB 显卡放不下；Windows 先挪到共享内存，742 秒后显存不足失败。就算显存够，输出只剩 16,656 tokens，也会截断在约 40 分钟处。

**现在**（`moss_worker.run_windows`）：
- 载入模型后先用处理器算出整段输入 tokens，再按本机此刻可用显存与上下文估算一个窗口最多能放多长（KV 覆盖全部输出预算、不中途扩容；预填充按每个输入 token 40 KiB；`plan_windows`）。能放下就照旧一次生成，同一输入结果逐字相同。
- 放不下就分成最少的窗口：目标切点前后 45 秒内找最安静的 0.8 秒切开，相邻窗口正好重叠 20 秒；同一个 worker 依次识别、模型只载入一次。回执 `window_plan`、`windows`（每段起止、tokens、结束原因、峰值显存）。
- 解码器显存不足时把当前窗口在静音处一分为二再试（最多 6 次）；只有音频编码阶段的显存不足才缩小编码批次重试。PyTorch 显存上限设为此刻实际空闲的显存，不再挤进共享内存。连 3 分钟窗口都放不下时几秒内失败并写明所需显存。
- 管线 `_normalize_moss_windows`：严格校验分段回执（从 0 秒到结尾、重叠正好 20 秒），用已有分块合并器按 ECAPA 声纹与重叠区文字拼接说话人，加审阅项“长音频分段识别”；载荷保留各段，缓存复用时同样拼接。缓存版本 `moss-full-context-v2`。
- 报告新增“MOSS 分段”一行；任务失败时也写素材时长；识别进度页显示“识别分段 i / n”。

**检查**（本机 RTX 5070 Ti 16 GB，桌面程序已占约 8.9 GB）：88 秒合成语音新旧 worker 输出逐字相同（513 tokens、峰值 2.10 GB）。128 分钟长音频（两段真实录音 A、B 按 A B A B 拼接）计划 4 段、实际 4 段（0–32 分、32–64 分、63–96 分、95–127 分），全部 EOS 正常结束，单段峰值 10.1 GB，总耗时 34.9 分钟；同一录音的两份副本里相同位置、相同文字的 386 对字幕，拼接后说话人编号一致 99.7%（这段素材基本是一个人在说）；3 个合成声音每轮打乱顺序、限窗 5 分钟分 6 段时，各段原生编号顺序不同，拼接后 212 段全部归到正确编号（合成声音差别大，属乐观情况）。真实识别队列（27 分钟录音、限窗 10 分钟）4 段跑完并存成工程（316 条字幕），报告与进度页显示分段。未在 12 GB 以下显卡、其他驱动版本上实测。决定见 [0110](../adr/0110-moss-context-windows-for-long-audio.md)。

## 2026-10-13（夜）没有 NVIDIA 显卡也能走完识别：云端引擎、时间来源标记、可替换对齐（源码，未打包）

**以前**：选云端识别也要本地 main 运行环境（云端 worker 借它的 Python）；FireRed 与 Qwen 对齐都被当成必须 CUDA；云端只有句段时间时按字数平均切开再当实测；非日语任务的 Qwen 对齐因探测函数写错从不运行。

**现在**：
- 云端 worker：冻结版 `2ByteASR.exe --asr-api-worker`、源码版当前 Python；请求与结果经标准输入输出，事件 `cloud_worker_launch` 记录启动方式。运行环境与 CUDA 门槛按实际选用的本地组件算，没有本地 GPU 组件时不探测显卡；FireRedVAD 不可用时退回能量 VAD（事件 `vad_backend_selected`）。
- 新云端引擎 MOSS-Transcribe-Diarize Pro（`twobyteasr/providers/mosi_asr.py`）：multipart 直传、异步任务、任务目录落盘、断线后只查询不重提、超过 60 分钟按 55 分钟分块、多块时说话人加请求前缀（不冒充同一人）、`keyterms` 最多 20 个每个 30 字（保留大小写，热词不等于词库校正）。
- 百炼 Filetrans 按模型表（`qwen31_asr.FILETRANS_MODELS`）分开：Qwen3-ASR-Flash 用 `input.file_url` + `enable_words=true`，无说话人、无热词；Qwen-Audio-3.1 用 `input.file_urls`、说话人与热词。工作空间地址解析在 `twobyteasr/providers/api_endpoints.py`（不会拼出 `/v1/v1`，拒绝把 Filetrans 发到 `/compatible-mode/`）。
- 识别热词顺序（2026-10-17）：Qwen3-ASR 上下文（64 个 / 600 字）、MOSS keyterms（20 个）、Filetrans 上下文（400 字）、可选模型 context_info 都用 `terminology.recognition_hotwords(snapshot)` = `GlossarySnapshot.hotword_terms`，不再用 `canonical_terms` 的存储顺序（个人映射按 (to, from) 排序，等于 Unicode 顺序）。分层：内置资料词（原顺序）→ 名字类且有误听写法 → 名字类或有误听写法 → 其他类别 → 机制 / 玩家用语 / 其他 / 未分类；只差大小写不算误听。只是视图，不进 `to_dict`，快照摘要不变；`canonical_terms` 与 AI 校对按文字挑词的顺序不变。
- 时间来源：每行记录 `timestamp_source`；只有句段时间且没有对齐测量的字幕，工程里 `word_timing.basis = uniform_display_estimate`，审阅清单提示“只有句段时间”。
- 对齐：`qwen_aligner_worker.py` 无 CUDA 时用 CPU float32（`TWOBYTEASR_ALIGNER_DEVICE` 可强制），回执加 `device`/`backend`；Apple Silicon 选 `mlx_qwen_aligner` 时 `run_qwen_aligner_worker` 改走 `mlx_worker.py`，回执协议相同（`qwen-aligner-units-v1`）。云端主力的句段按 `segment_alignment_key` 对齐（`forced_alignment_window`）。整段对齐失败时加审阅项“字级对齐失败”，任务不失败。
- 对齐模型的内存（2026-10-15）：Windows 上 `qwen_aligner_worker.load_aligner` 用只读映射读 `model.safetensors`（`read_only_state_dict` → `Qwen3ASRForConditionalGeneration.from_pretrained(None, state_dict=…)`，其余同官方 `Qwen3ForcedAligner.from_pretrained`），不再按写时复制把整份文件计入 commit；出错回退官方加载并记 `read_only_load_failed`，`loaded` 事件带 `weights_loader`。worker 默认 `OPENBLAS_NUM_THREADS=1`。任务中遇到 os error 1455（`asr.windows_commit_limit_error`）时审阅项写虚拟内存不足的说明；就绪检查用 `raise_errors=True` 取 worker 原始错误，归为 `system_memory`。分配失败（out of memory、`*_ALLOC_FAILED`、1455）时 worker 的 `failed` 事件带 `free_vram_mb`/`total_vram_mb`（释放模型前测）与 `commit_total_mb`/`commit_limit_mb`/`physical_total_mb`（`memory_facts`）；`windows_commit_limit_error` 在空闲显存比失败请求多 1 GiB 以上（无请求大小时 ≥ 2 GiB）时也判为 commit 用尽。日常 `daily-20261015-aligner` 是这一版（`2b469365`）；共享工作区之后改用下一条的共享模块。
- 本地模型 worker 读权重（2026-10-15 下午，本地分支 `claude/worker-page-file-20261015`，共享工作区已合入，日常尚未）：`moss_worker`、`firered_aed_worker`、`qwen_asr_worker`、`ctc_aligner_worker`、`qwen_aligner_worker` 都经 `twobyteasr/read_only_weights.load(torch, loader, modules, …)` 加载。Windows 上加载期间把 `safe_open`（`safetensors` 及按名字导入它的模块，如 `transformers.modeling_utils`）换成经 `mmap.ACCESS_READ` 读取的同等实现，把 `torch.UntypedStorage.from_file`（`torch.load(mmap=True)` 用它）换成只读映射；FireRed 自带加载器另打开 `torch.load` 默认映射（`torch_load_mmap=True`）。加载器、配置、dtype、设备放置仍是官方的；加载完 `ReadOnlyViews.detach` 把仍指向映射的 CPU 参数复制出来。任何异常记 `read_only_load_failed` 后用官方方式重载，`loaded` 事件 `weights_loader` 为 `read_only_map` 或 `official`；`TWOBYTEASR_READ_ONLY_WEIGHTS=0` 整体关闭。MOSS 的 3.12 运行环境按文件路径载入该模块（不能导入 `twobyteasr` 包）。上述 worker 都默认 `OPENBLAS_NUM_THREADS=1`。对齐模型此后不再自带 `read_only_state_dict`。实测见[计划](../exec-plans/active/2026-10-15-worker-page-file-1455.md)。
- Apple Silicon 主力 `mlx_qwen3_asr`（0.6B）/`mlx_qwen3_asr_1_7b`：按 VAD 窗口识别，只给窗口时间（`timestamp_source = vad_window`），字词时间交给对齐器。
- 执行前说明（`recognition_choices.run_disclosure`）：引擎、说话人来源、时间来源、上传去向、费用；失败不换服务商。

**检查**：`tests/test_no_cuda_cloud_asr.py`（33，含真实子进程对本机假服务器）、`tests/test_mlx_backend.py`（13，假 mlx 模块）；队列流程与真实窗口在 CUDA 隐藏、无运行环境下通过；合成基准与精度数字见[各平台能力与证据](platform-support.md)。**未做**：真实 MOSI/百炼调用（计费，等你同意）、真 Mac 上的 MLX。文字复核阶段的同类探测错误未修（修好会让选了 API 复核的人开始上传音频）。决定见 [0109](../adr/0109-cloud-recognition-without-local-runtime-and-honest-timing.md)。

## 2026-10-13 日语句首可选的 CTC 对齐校正

用户影响：装了日语 CTC 对齐模型（你 10 月 13 日同意下载，`jonatasgrosman/wav2vec2-large-xlsr-53-japanese`，约 1.27 GB）后，日语识别在停顿切点之后多一步：每条字幕的开头若 CTC 模型给的位置与独立参考（Qwen 对齐器实测的起点，没有时用当前起点）相差不超过 80 毫秒，就采用 CTC 的位置。同一集 157 个清楚停顿后的句首，中位误差 62 → 32 毫秒、40 毫秒内的从 29% 提到 52%（超过 250 毫秒的 16 → 18）。句尾不用 CTC（它的句尾普遍早 0.2–0.4 秒）。已有工程可右键“按 CTC 对齐模型校正日语句首（整个工程）”。没装模型时这一步跳过。数据见[本轮计划](../exec-plans/active/2026-10-12-roles-bilingual-timing-mcp.md)。

- `ctc_aligner_worker.py`（主运行环境子进程；GUI 不导入 torch）：协议 `ja-ctc-align-v1`，与 Qwen 对齐 worker 相同的 PCM 指纹、任务顺序与文字回执；`Wav2Vec2ForCTC` 输出 log-softmax，`torchaudio.functional.forced_align` 得到每个字的帧区间与平均后验，另返回模型自己的贪心转写。词表外的字记为 `<unk>`，标点不参与。加载前按依赖锁 `models.ja_ctc_aligner` 核对文件哈希。
- `twobyteasr/recognition/ctc_alignment.py`：`plan_jobs` 把同一说话人间隔 < 700 ms 的相邻字幕连成一段（窗口前后各 500 ms，≤ 30 s），别的说话人从不进同一任务；`propose` 实施 `ctc-start-v1`（与参考相差 ≤ 80 ms、移动 10–600 ms、每条至少 300 ms；同说话人前一条若结束在新起点之后，结束随切点移动）；`apply_to_runtime_cues` 在 `moss_firered_pipeline` 停顿切点之后调用，记运行事件 `ctc_start_refine`，首个片段若不是实测起点则标 `start_basis = "ctc"`。
- 工作台 `studio_ctc_refine.py`：按段经 `plan_cue_preview`/`preview_command` 取音频（与试听、导出同一音频图），首尾相接成一段 PCM 交给同一个 worker，`RefineStartsCommand` 一步撤销。
- 模型从哪里来（同日稍后）：模型工坊“字幕时间轴”页的“日语 CTC 对齐模型”卡下载（ModelScope 固定提交 → HF 官方，按锁定 SHA-256 校验，装完实际跑一次 worker）；`model_dir()` 依次找环境变量 `2BYTEASR_JA_CTC_ALIGNER_DIR`、模型根目录与仓库 `models/`，跳过安装未完成的目录。没装时识别跳过这一步，工作台的整工程动作不可点并提示去工坊下载。

## 2026-10-12（深夜）日语切点移到停顿处；成段对齐在真实停顿断开

用户影响：同一说话人连着说的两句，后一句的开头以前常比声音晚（标注集里中位晚 80 ms、最晚 230 ms），因为对齐器没测到这个切点，它是按字幕边界放的。现在识别结束前会在这类切点前 900 ms 内找明确的停顿（语音频带能量谷 ≥ 12 dB），把切点移到停顿结束处（最多移 400 ms），同一标注集变成中位晚 30 ms、最晚 150 ms；对齐器实测过的切点、别的说话人之间、被音乐填满的间隙都不动。工作台对已有工程提供同一步“按停顿校正日语切点（整个工程）”（一步撤销）。三层量测（模型、时间映射、画面呈现）与前后对比见[本轮计划](../exec-plans/active/2026-10-12-roles-bilingual-timing-mcp.md)。

- `cue_boundary_refine.py`（`pause-snap-v1`）：`candidate_pairs` 只取右侧句首没有实测（`start_basis != model`）的同说话人相邻对；`find_pause` 在语音频带（300–3400 Hz）能量上找切点前最近的清楚停顿，且停顿后必须有语音；`apply_to_runtime_cues` 改字幕起止并同步 `cue_edge` 片段，记运行事件 `cut_pause_snap`。在 `moss_firered_pipeline` 最终逐条对齐之后调用。
- `cue_forced_alignment.plan_runs`：同说话人相邻字幕成段对齐时，若两句之间 VAD 显示 ≥ 700 ms 的真实静音（`speech_regions`），在此断开（`break_before`），不再让一段对齐跨过长停顿。
- `studio_cut_refine.py`：工作台动作经 `plan_cue_preview`/`preview_command`（与试听、导出同一音频图）取每对切点附近的音频，后台计算，`SnapCutsToPausesCommand` 一步撤销。
- `japanese_morphology.phrase_scope`：工作台 AI 断句校验用当前文字现算的 nagisa 文节，不再用识别时的旧分析。

## 2026-10-14 英文字幕：任务语言 en、英文断句与校对规则、英→中翻译

用户影响：首页“字幕语言”可选**英语**，输出可选“英中双语”；英文字幕单词之间有空格、不在单词中间断开，每条不超过 42 个字符，校对只改识别错误、保留撇号与口语，译文/双语把英文翻成中文。中文与日语行为不变。

- **任务语言**：`language_rules` 增加 `EN="en"`（别名 en/en-us/en-gb/english；`QWEN_LANGUAGE_NAMES[en]="English"`；`TASK_LANGUAGES=(zh, ja, en)`）。自动判定：拉丁字母 ≥ 20 且汉字假名占全部字母 < 10% 为英文（中文里夹英文名仍是中文）。设置 `subtitle_language.recognition_language` 与 `RunOptions` 接受 `en`。`project_language` / `active_task_language` / `language_scope` 认得 `en`，`is_english()` 供各模块分支。
- **识别路由**（`moss_firered_pipeline.process_media`）：英文与日语一样把非 off 的时间轴后端改成 `qwen_aligner`（`language="English"`，对齐器按空格分词）；提早启动的 FireRed 结果丢弃；跳过 FireRedASR2-LLM 复核与两处中文词库替换；Qwen3-ASR 以 English 运行且不带中文术语提示（`asr.py`、`qwen_asr_worker.py`）。
- **文字规则**（`english_text.py`）：清理保留逗号句号、撇号（don't、players'）、连字符与大小写，弯撇号统一为直撇号，单独的 i 写成 I；拼接一律单空格；长度按含空格字符计（偏好 32、上限 42、最长 6 秒，阅读速度 17/20/25 字符每秒为舒适/提示/严重）。`text_rules.clean_subtitle_text` 与 `normalize_output_text` 在英文任务改用这套规则；`apply_editorial_segment_rules` 英文不套中文敏感词、规范写法与数字格式。
- **英文断句**（`english_segmentation.py`）：每段识别句（一个说话人、一句话）放得下就是一条；放不下按分值动态规划切开——句末 . ! ? 最优先，其次逗号分号冒号破折号，再次连词/关系词（and、but、so、because、when、which…）之前，再次介词之前，词间停顿 ≥ 0.35 s 加分；不以冠词/限定词、介词、连词、助动词、等着动词的主语代词结尾；不拆人名（连续大写词）、数字与单位、not/n't 与动词、所有格；每多一条有固定成本、过短片段加罚，以免切太碎。时间按对齐器单词（拼写匹配）取，未匹配的按字符在相邻实测之间分配；之后与日语相同按最终字幕文字再对齐一次（`align_final_cues(language="English")`）并把未实测切点移到停顿处（不跑日语专用 CTC）。AI 断句只发编号单词、只收“第几个单词后断开”，不能改字；不合法或超长的回答回退到本地规则。
- **成片时间**（`pipeline_runtime.finalize_english_cues`）：中文的 finalize 会把超过 16 字的字幕按汉字重切、合并单字与重复短句，并按中文字数算阅读时间，英文不走它；英文只做帧量化、按 20 字符/秒给最短显示时间、最长 6 秒、同一说话人不重叠，然后沿用与文字无关的起音校准、阅读尾、短空隙补齐与显示尾保护。
- **AI 校对**（`polishing.ENGLISH_POLISH_RULE`）：只修正有来源或语境支持的识别错误（同音近音词 their/there、your/you're、its/it's…，拆开或粘连的单词，词库拼写），不翻译、不润色、不换同义词、不补主语改时态；保留 gonna/wanna、语气词、俚语脏话、重复与不完整句；缩写保留撇号，I 大写，句首大写；不改数字写法；只在句末或明显停顿处修正标点。英文不套中文数字规则；`content_scene.language=en-US`。
- **工作台 AI 智能断句**（`sentence_refine.ENGLISH_REFINE_SYSTEM_PROMPT`）：只在空格处切（切点必须是单词的最后一个字符），同样的优先与禁止规则，没有“插空格”动作；每段至少两个单词（以 . ! ? 结尾的一词短句除外）。
- **翻译**（`subtitle_translation`）：英文来源用 `_EN_SYSTEM_PROMPT`（英语游戏实况 → 简/繁中文，专名按“英文 = 中文”对照，俚语意译，GG/OK 等缩写可保留）、`EN_PROMPT_VERSION="en-zh-subtitle-v1"`（缓存与日文分开）；校验：至少三个词、12 个字母以上的英文句必须译成含汉字的中文，原样返回或整句英文判为失败，短词（GG、名字）可原样保留。`recognition_translation` 对 ja 与 en 都翻译；导出文件后缀由工程语言得出（`.en.srt` / `.zh.srt`）。
- **工作台**：质检按工程语言：英文按字符（含空格）计读速（> 20 提示、> 25 严重）与行长（> 42）；合并字幕（相邻与多条）英文用单空格拼接。
- **检查**：`tests/test_english_subtitles.py`（语言判定、设置与运行选项、清理、断句规则、名字数字不拆、对齐器时间、AI 断点校验、翻译提示与校验、工作台断句与质检、合并）；`scripts/verify_english_local_flow.py`（本机 Windows 语音合成两位说话人的英文短片，本机模型整条识别，不上传）。

## 2026-10-12 识别按语言分流；日语字级时间由 Qwen3-ForcedAligner 实测；MOSS 解码不再走 MATH 注意力

用户影响：日语素材不再被当成中文——不送 FireRed/Paraformer，Qwen3-ASR 复核不再把日语翻成中文，日文汉字不再被转成简体，假名计入字数，断句按 nagisa 词性推出的文节边界（不在词中切、不把修饰语和中心名词拆开、感叹词另起一条）；多角色动画在“主播优先”下保留 Qwen 复核支持的其他角色；日语字幕的字词时间由模型实测（同说话人相邻字幕成段对齐），剃刀按它切。MOSS 长上下文生成速度：同一集《日常》1420 s 从约 13 → 34 tok/s。长期决定见[决定 0105](../adr/0105-task-language-forced-alignment-and-bilingual-records.md)，数据见[本轮计划](../exec-plans/active/2026-10-12-japanese-alignment-bilingual-moss.md)。

- **任务语言**：`RunOptions.recognition_language`（auto/zh/ja，来自首页“字幕语言与输出”，设置 `subtitle_language.*`）→ `RuntimeContext.requested_language`。MOSS/VAD 之后 `language_rules.resolve_task_language` 决定 `RuntimeContext.task_language`（手动优先；自动按主力转写假名占比，假名 ≥4 且占假名+汉字 ≥12%；再看 ASR 自带语言；否则中文），事件 `TASK_LANGUAGE` 带证据，工程写 `generation_metadata.language`。`language_rules.active_task_language()` 读它；Studio 处理某工程时用 `language_scope(project_language(project))` 覆盖本线程。模型角色表 `MODEL_LANGUAGE_ROLES`（转写/对齐/说话人/语言识别分开）。
- **日语分流**（`moss_firered_pipeline.process_media`）：`run_firered_stage` 在日语任务把任意非 off 时间轴后端改成 `qwen_aligner`（事件 `timeline_backend_rerouted`）；FireRedASR2-LLM 争议复核跳过（`stage_skipped reason=japanese_audio`）；术语库 `apply_to_segments` 跳过；`reconcile_firered_moss_qwen` 不做繁简转换；`text_rules.normalize_output_text` / `apply_editorial_segment_rules` 只做清理（不繁简、不删“呃”、不套中文规范词/数字/三连口吃收敛）；MOSS 原文的「、。」先转成空格保留停顿（`japanese_display_source`）；AI 校对提示词前加 `JAPANESE_POLISH_RULE`、不加中文数字规则；`content_scene.language=ja-JP`；派生阶段缓存签名加 `task_language=ja`（中文签名不变）。Qwen3-ASR worker 的 policy 增加 `language`（中文任务仍为 `Chinese`；日语 `Japanese`；自动未定为 `None` 让模型识别），并回传模型识别的语言；日语任务不发中文术语上下文。
- **内容字**：`language_rules.CONTENT_CHAR_CLASS` 统一加入假名（含ー、々，不含・），`text_rules.content_only/content_exact`、`segmentation`、`segmentation_alignment`、`polishing`、`text_similarity` 共用；中文文本不含假名，结果不变。
- **对齐器**：`qwen_aligner_worker.py`（主运行环境子进程，`qwen-asr==0.0.6` 官方模型/处理器/`fix_timestamp`，权重 `Qwen/Qwen3-ForcedAligner-0.6B@c7cbfc20`）。单位由 `forced_alignment.word_units`（nagisa 词，NFKC 内容字逐字对回原文 `[char_start,char_end)`，数字串合并）与 `char_units`（词内逐字，numbers/latin 整体）生成，按官方格式填 `<timestamp>` 插槽；每个插槽保存原始值、修正值、修正方式（`monotonic_repair_kinds` 与官方 LIS 一致：model/nearest/interpolated/unanchored）与窗口内后验（峰值、±1 格质量、标准差）。`reliable_segments` 只暴露实测边界（规则见决定 0105），`cover_display_span` 让片段覆盖 ～♪ 等符号。时间分辨率 80 ms；单次窗口上限 300 s。`asr.run_qwen_aligner_worker` 校验 policy、PCM 哈希、任务顺序与文字回执；未安装抛 `AlignerUnavailableError`（复核项“缺少对齐模型”）。
- **两段式**：第 4 阶段 `transcribe_qwen_aligner_reference` 按 MOSS 说话人片段（键 `speaker@start-end`）对齐，token 带 `source=qwen-forced-aligner`、`alignment_key`；`build_moss_host_primary_segments` 在对齐器模式不把这些 token 当文字证据（`firered_text` 为空），只记 `caption_arbitration.forced_alignment_window`，最终时间归属 `Qwen3-ForcedAligner`；`acoustic_words` 只取本片段自己的 token 并标 `model=qwen3_forced_aligner`。定稿后 `cue_forced_alignment.align_final_cues` 对最终字幕当前文字对齐：`plan_runs` 把同一说话人、间隔 ≤600 ms、中间没有别人的相邻字幕合成一个对齐段（文字以空格连接，最多 8 条/30 s），窗口两侧各留 300 ms 但不伸进其他说话人的字幕，结果由 `split_run_row` 按条拆回（跨条的合并片段丢弃，不算实测）；逐条单独对齐时余量里的邻句字会被当成本条首字（29/83 条），成段对齐后为 0。插槽落在窗口第一格或最后一格时标 `window_edge`（被截断，不暴露为边界）。`create_studio_outputs` 写 `asr_evidence["cue-align:<cue_id>"]`（只差空白时按非空白字重映射，其余变化不采用）并把它放到该字幕 `evidence_refs` 首位；`cue_word_alignment.evidence_tokens` 遇到这种行只用它。
- **断句**：日语任务在断句前用 `japanese_morphology.tag_texts` 把各段文字交给主运行环境里的 nagisa（`qwen_aligner_worker.py --tag-only`，无模型、约 1.5 s），`bunsetsu_breaks` 按词性推出文节可断点与强断点，`build_document` 映射到全任务的内容字轴并存入 `RuntimeContext.japanese_phrases`（事件 `japanese_morphology`；不可用时事件 `japanese_morphology_unavailable` 并退回近似规则）。`segmentation.chinese_word_spans` 在日语时返回 `language_rules.japanese_phrase_spans`：先按内容在任务全文里定位（任意子串都可查，重复句须各处一致才允许切），找不到（工作台编辑）才用文字类别近似规则（内容词＋其后平假名，连体词向后黏，数字连量词，拉长感叹词另起）；`semantic_restart_boundary_offsets` 在日语时返回强断点作为本地修复的优先切点；两字孤条合并时日语开头词（いや、ねえ、まあ…）并入后句。缓存签名 `japanese_rules=ja-text-v2-bunsetsu`。`grouping_request.grouping_system_prompt` 日语用 `japanese_grouping_system_prompt`（同一协议）。长度上限中日共用。
- **主播优先下的其他角色**：主播筛选把名单写在校验后的浅拷贝上，外层结果从未带 `host_speakers`，`restore_qwen_supported_dialogue_segments` 实际每次提前返回（中文同样，未改，见已知问题）。日语任务在恢复前从 `speaker_stages.selected_hosts` 补回名单（事件 `host_speakers_propagated`）；恢复段用与主稿相同的日文显示文字，对齐器 token 只作该段自己的时间窗。
- **MOSS 解码**（`moss_worker.py`）：`install_decode_attention` 在 q_len=1 且无 mask 时把 GQA 每组两个 query 头折进查询长度，用 bf16 `matmul` + fp32 softmax（Transformers `eager` 注意力的算法，不展开 KV）；其余调用走原 SDPA（prefill 仍按 10 月 11 日的展开 KV 策略）。`growing_kv_cache` 预分配 KV（容量 = 输入 + min(预算, 时长×10+2048)，超出按 25% 增长）。回执增加 `attention_policy.decode/decode_counts`、`kv_cache`、`decode_window_tokens_per_second`（每 500 token）、`final_context_tokens`；心跳的 `tokens_per_second` 从第一个生成 token 起算，prefill 期间发 `prefill_running`，界面显示“正在读取整段音频上下文”与“上下文 N tokens”。
- **识别后翻译**：`pipeline_runtime.complete_media_run` 在写工程前调用 `recognition_translation.translate_runtime_cues`（仅 `subtitle_output != original` 且任务为日语）；结果进 `generation_metadata.translation_records/translations`；失败只加复核项。工程按 `subtitle_output.mode` 初始化 `studio_state.bilingual`。

## 2026-10-12 识别记录、查看详情、模型工坊开启变快；三页共用侧栏

用户影响（候选 EXE，复制的你的配置：117 份识别记录、118 个工程，110% 缩放；“改前”为改前源码）：识别记录第一次 3.6 → 0.34 秒出现卡片（第一次升级后约 1.9 秒在后台读完，之后 0.37 秒全部完成），再次 0.47 → 0.07 秒；查看详情 1.5 → 0.18 秒，每次打开不再留下约 100 MB；模型工坊 0.84 → 0.63 秒，再次 0.16 → 0.08 秒；三页侧栏同宽（110% 下 255 像素）。证据见[本轮计划](../exec-plans/active/2026-10-12-playback-pages-regressions.md)。

- **识别记录摘要索引**：列表只读轻量摘要。每份报告第一次读完后，列表字段存进 `<用户数据根>/cache/recognition-history-index.json`（`recognition_history.default_history_index_path()`，`HISTORY_INDEX_SCHEMA = 1`，并记 `OUTCOME_VERSION`），以报告绝对路径为键，`*_字幕任务报告.json` 的 `mtime_ns` 与 `size` 都不变才算命中；索引不放在 reports 目录。缺失、损坏或版本不符时整体视为空、后台重读，不报错；写入用临时文件加 `os.replace`。
- **读取与过期保护**：进入页面时后台线程 `_check_on_entry` 重新列目录、只读新增或变化的报告；`refresh()`（刷新、语言切换、任务结束）在界面线程列目录，≤192 KB 的变化报告在 40 ms 预算内当场读，其余交给 `history-report-reader` 线程。后台结果带代次 `_generation`；摘要按 (路径, mtime, size) 存入；页面已离开只记 `_render_pending`。损坏文件在侧栏摘要提示里写出文件名、不变就不再重读；被占用的不缓存。“重新扫描 / 修复记录索引”在后台跑 `repair_recognition_history`，完成后强制重读。
- **列表与搜索**：搜索在全部摘要 `self.records` 上过滤，不依赖已建好的卡片；卡片每次建 20 张（`PAGE_SIZE`），滚到底或点“显示更多”续建；后台在读时摘要行显示“正在读取 N 份报告…”。
- **查看详情**：只读被点的那一份报告：≤256 KB 当场解析，更大的在 `history-detail-reader` 线程解析，对话框先显示“正在读取报告…”。线程只拿到页面信号 `_detail_loaded`、请求编号和路径，由页面槽 `_on_detail_loaded` 按 `_detail_requests` 装入；对话框关闭后迟到的结果丢弃（候选 c1 曾在 6 次页面实测中有 1 次 0xC0000005，未复现、未定根因，改成这一交接后 c2 12 次 216 次打开无崩溃）。原始 JSON、文本框与高亮在第一次展开时才生成（超过 20000 行不加高亮），关闭后 `dialog.deleteLater()`。
- **模型工坊**：`update_runtime_settings()` 只在 `_refresh_signature()` 变化时刷新（models 设置、界面语言、`secrets.dat` 与 `model-readiness` 的 stat、`environment.preflight_cache_token()`、上次注册表扫描指纹、下载/删除中的模型）；下载完成、删除、存储管理、语言切换与显式 `refresh()` 仍整页刷新。再次进入时后台线程 `workshop-registry-check` 重扫注册表（只看文件），不同才 `refresh(registry=…)`。一次刷新内每个 (模型, 角色) 只算一次（`_state_memo`）；就绪回执按 mtime/size 缓存（`_readiness_status`）；`environment.environments_hash()` 按 `dependencies.lock.json` 的 (路径, mtime_ns, size) 缓存。
- **共用侧栏**：模型工坊、识别记录、术语库用 `ui_navigation.WorkspaceSidebar`：固定 `SIDEBAR_WIDTH = 232` 逻辑像素（`ui_zoom.set_size` 随缩放），页面内容加在 `sidebar.body` 并自动换行；导航按钮样式写在导航自身（`navigation_item_qss`，行高 42，选中项不再有强调边框），侧栏框 `sidebar_frame_qss`，都随主题刷新；按钮只接受键盘焦点。`ui_zoom.apply_to_changed(root)` 在切换页面时跳过“已按当前缩放处理且控件数没变”的页；`ui_zoom.set_sheet` 按当前缩放直接设置逻辑像素样式表并记下基准；语言遍历对没变化的控件盖签名跳过（`_pass_signature`），`LanguageEvents.flush` 按 C++ 指针记祖先。

## 2026-10-12 识别结果的格式空白在交付前统一清理

用户影响：新识别结果不再带「这里怎么办 」这类句尾空格，AI 校对也不再为只差空白的句子另提“删去「 」”；句中停顿空格（「对 对 很不错啊 嗯」）、英文词间空格和规范词里的空格保留。已有工程不在打开时改写。证据见[本轮计划](../exec-plans/active/2026-10-12-playback-pages-regressions.md)。

- 来源：第 9 阶段断句 `asr_provider_snapshot.restore_source_text` 按内容字计数从原句切片，两句之间的空格并到左句句尾；`validate_grouped_text` 要求逐字相等，之后 `finalize_cues`、`project_from_runtime_cues` 都不去首尾空白。现在 `validate_grouped_text` 只允许丢掉句边界上的空白（`strip_boundary_space`），内容字与句中空格仍须逐字守恒。
- 统一处理点：`pipeline_runtime.normalize_delivered_cue_text` 在 `complete_media_run` 建工程、盖交付戳之前对最终字幕各跑一次 `text_rules.normalize_format_whitespace`（去每行首尾空白含全角/NBSP/制表、零宽字符、贴着全角标点的空格；连续空白并成一个半角空格；换行保留；幂等），改动写进运行记录 `cue_format_whitespace_normalized`。字级对齐按内容字下标，去句尾空格不移动任何字时间。
- 下游：剃刀与 AI 断句在空格处切时不把空格留给任何一段（见[工作台架构](studio.md)）；AI 校对的“只差空白”不成建议；质检不再把 CJK 之间的单个停顿空格当问题。

## 2026-10-11 显示重叠保护按位置建表：识别不再在“保存工程”一步失败

用户影响：688 秒素材第一次完整识别（修好 MOSS 后）跑完全部阶段，最后在“保存识别结果与工程”失败：`cue 24 has invalid timing 102280..1067`；没失败的任务也可能把某句的结束时间改成另一句的。现在同一素材完整识别通过。

- 原因：`finalize_cues` 里“字幕保真恢复”（`subtitle_fidelity.recover_final_content`）补回的句子沿用分组阶段的编号，可能与已有句子重复（这次是 1、2）；之后的“显示重叠保护”（`display_timing.protect_runtime_display_tails`）按编号建表，同号的两句共用一份声学区间和结束时间，于是 102 秒那句拿到了开头“是啊”的结束时间 1.067 秒，开头那句也被截短。重叠保护挪到保真恢复之后，是共享工作区里尚未提交、已进日常版的改动。
- 修正：`protect_runtime_display_tails` 内部按位置建表，审计里的 `left`/`right` 仍写原编号；最终仍按时间排序后重新编号。回归测试 `tests/test_six_usage_fixes.py::test_overlap_protection_keeps_cues_apart_when_recovered_cues_repeat_an_id`。

## 2026-10-11 MOSS 长音频变慢：预填充不再走 MATH 注意力

用户影响：688 秒的剪后时间轴音频，MOSS 曾在用户机器上 26 分钟只生成约 2500 tokens（1–2 tokens/秒）。同一输入现在约 3 分钟完成（GPU 空闲时），显存峰值从 14.5 GB 降到 3.5 GB，结果文字与说话人不变。

- 原因：MOSS 文本部分是分组注意力（16 个查询头、8 个 KV 头）。Transformers 让 SDPA 用 `enable_gqa=True`；在本机 RTX 5070 Ti（sm_120）+ torch 2.11 上 FLASH 不可用、EFFICIENT 不支持 GQA，默认调度落到 MATH，预填充把 16×N×N 的注意力分数整块放进显存，随输入长度平方增长。9077 个输入 token 时多出约 11.6 GB；再加上其他程序占用的显存，驱动把显存挤到系统内存，生成速度掉到每秒 1–2 个 token。
- 修正（`moss_worker.install_prefill_attention_policy`）：启动时实测 FLASH/EFFICIENT 能否跑 GQA；不能时只在预填充（查询长度 > 1）把 KV 头展开后调用同一个 SDPA，单 token 解码不变。第一个 token 出现后释放预填充的临时显存。策略写进执行回执 `attention_policy`。
- 记录：worker 心跳带实测 `tokens_per_second`、`vram_free_gb`、`allocated_gb`、`reserved_gb`；回执带 `phase_seconds`、`first_token_seconds`、`decode_tokens_per_second`、`prefill_peak_allocated_gb`、显卡名称与算力版本。识别进度页显示“生成速度”和“显存可用”，显存不足 1 GB 时注明“显存将满”。
- 不变：整段单上下文、提示词、生成上限、说话人流程、缓存版本。


## 2026-10-10 FireRed 窗口重叠只保留一份，断句保住模型边界与实测字时间

**以前**：打包程序走 FireRed worker，38 秒窗口每 36 秒一个，`normalize_firered_worker_result` 把每个窗口的字全部拼接，每个接缝重复最多 2 秒字词（例：第 112 段 396 秒起“继续继续有话题…”出现两份），带有这些字的字幕被判 `overlapping_token_streams` 而没有逐字时间。断句阶段，模型给出的边界随后被本地修补改动：`repair_mid_word_adjacent_cues` 因 jieba 把“叠上｜任任泽”读成“上任”，把“任”挪过 0.83 秒停顿（“叠上任｜任泽”）；超长单条的本地切分把“影袭影袭影袭”切成 2+1，时间来自 MOSS 均分估计（170.992 秒落在第一个“隐袭”中间），因为该段处于重叠锁定，FireRed 的“隐袭”与字幕“影袭”拼音不同而整段不被采用。

**现在**：worker 结果按相邻窗口重叠中点分配字词归属（与源码进程内路径一致），窗口文字随之重建。`segmentation_alignment.alignment_key` 把前后鼻音、平翘舌视为同一对齐键；锁定段的最长连续匹配要求封顶 8 个字。本地长句切分对“同一词重复串中间”加罚；相邻字幕挪字时，若切点就是带 ≥0.3 秒停顿的识别句界，或会拆开同字叠用，就不挪。`call_grouping_api` 每批写 `grouping_trace` 事件：输入段、模型原始边界与文字、最终边界、每条字幕起止及是否落在 FireRed 实测字边界。

**依据**：用该任务保存的断句输入（`speaker-evidence/polished.json`）与同一模型重放：改前“叠上任｜任泽”“影袭影袭｜影袭…”与正式结果一致；改后为“叠上｜任任泽…”（45.10–47.28 / 48.11–50.01 秒）与“……影袭影袭影袭｜这次学聪明了伤害一样”（切点 171.70 秒，起止均为实测）。同段内部切点落在实测字中间：2 → 0。已有工程不会自动改变，需要重新识别才用到新的 FireRed 合并与断句。

## 2026-10-10 环境检查与模型目录扫描不再重复

`environment.reuse_ready_probe(key, probe, is_ready)` 在本次开启期间只沿用“通过”的子进程检查结果；键由调用方给出，含 `runtime_identity(直译器)`（直译器文件与 site-packages 目录的 mtime/大小，装/升/删套件即变）、模型目录与源码目录身份、`CUDA_VISIBLE_DEVICES`。失败结果从不沿用；`reset_preflight_cache()`（环境修复、模型下载完成时调用）一并清空。使用者：`hardware.ready_torch_probe()`（识别前门槛的 torch/torchaudio 与 CUDA 检查、`asr._cuda_runtime_ready`、冻结模式 MOSS 预检共用一次）、`asr._model_runtime_probe`（遥测标 `probe_reused`）。`collect_gpu_telemetry` 的剩余显存仍每次实测，因为它决定调度。模型登记扫描用 `runtime_paths.single_scan()`：同一次扫描内路径只解析一次、模型关联记录只读一次，扫描结束即丢弃，安装/卸载/解除关联后的下一次扫描照旧看到新状态。源码模式 FireRed AED 在主进程内加载带来的约 10.5–11GB 驻留（第二次起不回落、第三次不再增加）与打包版回收实测见[本轮计划](../exec-plans/completed/2026-10-10-performance-round2.md)；可重跑的识别审计为 `twobyteasr/acceptance/perf_recognition_audit.py`（`scripts/verify_perf_recognition_headed.py`）。

## 2026-10-09 识别前环境检查并行

`environment.preflight_roles` 并行运行各角色的深检查（每个是独立解释器进程并导入 torch），失败仍按请求角色顺序汇总。深检查结果只在进程内缓存，所以每次启动程序后的第一次识别都会付这段时间：暖缓存 MAIN 约 2.7–2.9s、MOSS 约 5.1–5.2s，依序 7.7–8.1s，并行 5.2–5.3s。`llm_config._read_secrets` 按 (路径, mtime_ns, size) 复用解密结果，写入时失效。155 秒片段的本机识别实测与源码模式 FireRed 主进程内存限制见[性能计划](../exec-plans/active/2026-10-09-performance-overhaul.md)。

## 2026-10-09 说话人交接先看可信字词边界

`display_timing` 政策4共用于新识别最终显示区间和已有工程显式交接修复。`cue_words` 的完整文本匹配优先于粗句段范围，且按当前工程时间映射、限定本句说话人。完整对齐后只修改内文拼写时，可分别保留未修改的首词或尾词边界；孤立局部词、MOSS均分显示估算不能充当可靠发音证据。独立时间轴的旧来源不能映射到当前钟时保守待审，不直接拿源时间比较。

可靠词证据显示已经接话时，上一句结束取“下一句显示起点”和“本句实际末词终点”的较晚者，避免截字；真实字词重叠只去掉发音结束后的阅读拖尾。明确确认的独立双人重叠证据优先保留。证据不足时仍保留重叠，不按S00/S01标签猜测谁在说话。`extend_cue_tails_by_speaker` 最多200ms的阅读延长遇任何说话人下一次开口即止，另一个人正在说话时也不增加尾巴。

用户171条结果的副本7处收口，“我会了”4850→4540ms；下一句显示4533ms，仍有7ms量化重叠，不冒称绝对零重叠。模型字证据不等于人工听审。本轮未重新识别整段、未修改识别或工程schema，详见[计划](../exec-plans/completed/2026-10-09-compact-overlap-handoffs.md)。

2026-10-08 字词与来源回执：新任务在 `attach_timeline_result` 创建独立 caption receipt，绑定冻结任务区间、片段实例、父 cue、job/revision；`stamp_result` 补齐提交身份。MOSS 句界均分字戳明确标为显示估算，独立 FireRed 声学 tokens 保留在 arbitration，自动重断句只接受可完整匹配的真字边界。旧结果恢复必须通过 recognition_result 完整封印及任务指纹校验，不按文本相似度或列表下标认领父来源。Studio AI 断句走当前 group provider，显式 JSON 契约、每批最多两次可取消请求，分别记录传输/解析/字段/应用失败，仅失败 cue 可重试；校对与断句状态分账。实际模型仍可能给出不合格建议，护栏拒绝且保留原字幕。参见 ADR0096。

## 2026-10-08 剪后 FLV 输入内容时钟

`prepare_recognition_input` 在缓存命中前通过 `timeline_media.resolve_audio_layers` 解析冻结音频图，工作线程复用 `IndexedMediaCache` 的逐源扫描/生成锁及 continuous proxy。内容域片段坐标不得直接寻址有 PTS 空洞的原 FLV。v2 缓存含实际逐源映射与代理身份、完整图/片段实例/源身份，校验 16k mono PCM16 样本数及 WAV SHA；旧 v1 留存而不复用。所有主稿/对齐/复核仍读取同一任务 WAV；最终结果仅继承冻结工程副本，时间域为工程时间。参见 ADR0095 与 active 2026-10-08-edited-flv-recognition-sync。

## 2026-10-08 当前模型可用范围

当前工坊/首页及主稿路由移除 VibeVoice 两版与 DiariZen 独立身份入口；旧下载/安装 key 在准备或落盘前明确拒绝，直接旧 Vibe worker 请求也报退役错误。speaker_strategy 仅返回所选主转写的 MOSS / native 原生标签，不再加载额外身份模型。MOSS 完整任务一次上下文与既有 FireRed/Qwen、术语/数字/人工修改保护不回退。历史工程的 Vibe/Diari 来源标签、时间与身份恢复处理继续兼容，仅是旧结果读取，不赋予模型可用性。两模型专用 runtime/权重已清理，当前其余组合保持；下方可选模型段为历史集成记录。

## 2026-10-07 R3 最终实际识别合同

同输入all_dialogue的源码/冻结MOSS冷调用1/1/1、完整223.296s上下文、8原生feature块与相同163cue正文已实际核验；缓存0/0/0，旧独立块不恢复。Diari同稿真实105区间分析影响最终141cue归属；重叠混合正文保守单来源待审，不复制给所有活动身份。Vibe实际1.5B固定版本77原生连续块/尾flush、MOSS0、133cue，家族选择、worker、缓存/报告一致。

alternate host筛选已实际执行且留存到工程诊断：B135→135，匿名UNCONFIRMED保守全保留；C131→129，另一冷原生会话与all_dialogue有文字差异，不能仅凭数量评价。Vibe tokenizer高斯声学采样不因文本temperature0而保证重复原生文字一致；旧新65块有待听审材料，未记录RNG不能唯一归因。所有真人身份/声学质量未签收。最终9组/219工程门与1323匿名cue材料见R3交付；缓存主模型0与辅助真实调用分别记录。历史过程段不代表最新验收状态。

2026-10-07 R3预冻结：可选原生主稿和Diari身份转换后、Qwen之前共用覆盖筛选；all_dialogue保留原文字/字对象/时间/身份，host_priority按现有持久性及文字启发式选匿名主播候选并保留可靠FireRed独立短插话。没有人工确认就不把候选当真实人物。覆盖policy/mode/身份后端进入对应缓存合同，MOSS原生合同保持。实际筛选决策进入host_filter_summary及现有speaker_recovery自由诊断字段，最终候选刷新时保留；不改工程schema，不给同场活动人物复制混合全文。11项保护通过，固定R3正常任务待验证。

## 2026-10-07 统一候选的本地复核输入与下游保护

本地重切之后继续执行严格逐归属来源全文校验。同匿名标签的真实重叠来源可能在邻句修复排序中穿插；不能用字符多重集合放宽校验或复制混合全文给多个活动人物。若重切产物不再保持来源顺序，保守返回本批逐来源完整句，恢复原文字/归属/原始区间，并记录`grouping_local_source_boundary_fallback`及长句待审warning。固定首构建的真实Diari任务由此暴露硬失败；修订缓存CPU复放14批成功只是下游证据，新冻结推理仍需实际执行。原有finalize对同匿名标签进行单轨显示消碰撞，可能裁减显示重叠；原始身份/区间/字证据独立保留，不能声称最终显示时间等于全部原始重叠或已验证声学质量。

本地Qwen3-ASR源码/冻结入口共用正式独立worker，实际媒体标题/已冻结术语context、batch/max_new_tokens、16k mono float32 NPY均显式入manifest；不再由source inprocess与frozen PCM16桥分别决定输入。`speaker-evidence/qwen-native-windows.json`先保存全部原始窗口回执，再验证policy、完整ID顺序、样本数、PCM SHA、范围和context SHA。最后不满batch的窗口必须返回；少段/重复/乱序/错误输入回执报错，不能zip截断或用成功文字掩盖错误契约。Qwen仍按既有人声VAD短窗做复核，主MOSS仍是完整任务一次上下文/原生内部feature块，不恢复应用独立切片转写。

`reference_consensus_edits`的legacy粒子集合补齐哦/呃/嗯，保持canonical粒子拒绝；参考文字可以留为未决候选，不能绕过保守拒绝替换正文。普通双参考支持的非粒子同音、术语/数字及人工修改保护继续保留。`qwen-worker-shared-float32-v1-particle-safe-v1`进入派生缓存签名，旧结果文件保留而不作为本契约的新判定。

任务人数以RunOptions创建并冻结的RuntimeContext.expected_speakers为准，MOSS host筛选与primary cache签名共同读取它；单独修改旧兼容facade不代表新任务人数已改变。基础对照统一all_dialogue/输入SHA/Qwen配置，云校对及AI分句关闭；host-A/B/C分别另测host_priority，字幕数量变化不是准确率指标。冷MOSS以本轮worker启动事件与1/1/1证明，缓存以0/0/0/空PID证明，旧生成PID和耗时只留来源材料。

本轮实际推理/正常GUI验收状态只看PROJECT_STATE与当前计划，不能继承下文旧source/frozen验收。历史两cue的具体下游差异及可重放证据见[专项取证](../reports/archive/2026-10-07-unified-moss-qwen-downstream.md)。统一协议和保守修订的替身测试只证明工程契约，未人工标注则人物身份、漏词与声学准确率仍未验证。ASR输出、工程与settings schema不变。

## 2026-10-06 可选模型与证据精度

`optional_model_worker.py` 固定上游接口与断网加载；`optional_model_process.py` 沿既有可取消进程runner传完整任务PCM、冻结任务模型/术语。DiariZen v2独立全局身份分析，`optional_speaker_evidence.py` 保存区间/RTTM/重叠并保守逐段归属；没有可靠文字的活动不补词。VibeVoice两版本一次官方连续streaming_generate，配置决定帧/块/lookahead，原生文字/身份/块范围可追踪。检查点版本不共享结果身份；DiariZen缓存绑定完整PCM SHA、revision和worker输入。

`optional_timing.py` 只接受全文字词序一致的真实FireRed字边界；未对齐正文保持完整原生块和待审项，独立于字级显示护栏，不均分字戳、不以MOSS概率评分。文字所有者、精度、speaker evidence及unknown概率穿过本地仲裁写入工程。派生时间轴的owner/cache模式为`vibevoice-native-chunk-measured-words-v1`，报告明确VibeVoice文字与FireRed声学证据。机制见ADR0092；真实验证与失败范围见PROJECT_STATE/本轮计划。

Windows源码与Source7966a7bf…冻结实际223.296s输入均通过：一次连续77块（22帧、4帧lookahead、24k重采样），DiariZen完整任务105原始区间，local capacity4/global cluster limit20分别记录；原始RTTM padding越界保留并显式裁剪到任务长。12秒非连续剪辑派生输入两worker的192000样本与PCM SHA一致。7B只通过完整下载/环境和实际资源检查，BF16张量最低量超总显存，加载/推理BLOCKED。上述是工程与输入契约证明，人工身份/漏词听审未执行。

## 2026-10-06 MOSS 整段上下文

MOSS 调度以任务统一16k float32 PCM为唯一音频输入，通过完整NPY运输给一个独立worker；时间从任务0秒开始。Studio先渲染剪后音频，MOSS不重新读取未剪原媒体。旧180s/20s应用切片、并行manifest及队列预热分块路径停用；旧performance键保留兼容但无法启用旧请求。官方processor内部30s特征块与映射保留，同一次generate内Whisper编码batch2，OOM时仅允许同完整输入batch1重试一次。

`full_context`、`moss-full-context-v1`、提示版本、生成策略、实际任务PCM指纹、worker/官方实现/模型配置和运行库身份进入MOSS缓存签名；新文件名`moss-full-context-{signature}.json`不读取或覆盖旧`moss.json`与`moss_chunks`。派生主稿/可选复核/校对/断句（含子批次）/最终时间轴加入上下文契约版本，audio/VAD/FireRed/Qwen独立证据签名保持。缓存复用单独生成本轮回执：0应用请求/0worker/0生成、空PID、无新token/显存与0执行耗时；原PID、tokens、重试、耗时只留source_execution，不冒充本轮推理。完整输入、单chunk、原生标签校验后直接规范化，不走历史跨块身份合并器；已有注册主播身份与筛选策略继续，并记录raw→internal映射及各阶段分布。

生成依据实际展开input_tokens、text_config.max_position_embeddings与时长预算（24 token/s，至少2048，预留32上下文token）；无固定8192上限。EOS、token_limit、异常停止、解析不完整与VAD尾部缺口分别报告；不完整结果不作为完整MOSS缓存写入，原始输出与错误阶段保留。SDPA/eval/inference_mode，不升级环境、不回退独立音频块。进度事件记录真实阶段、耗时、最后有效活动和token；heartbeat不重置无活动超时，不显示已听秒数。

源码真实223.296s/3572736样本一次worker/generate：2990输入、3197输出、EOS、原稿到223.11s；135原段/4原生标签，三模型本地流程最终163cue。旧报告3/4局部→5全局与新4标签只是分布，不能证明真人身份准确。无逐speaker人工标注；重叠漏识别未被宣称修复。源UI正常入口已验七阶段不定进度、真实工程保存重开/名字颜色/10份SRT及JSON导出。冻结核验与全部限制见[本轮计划](../exec-plans/completed/2026-10-06-moss-full-context.md)。

## 2026-10-06 任务身份、来源时间与本地确认词条

识别启动冻结job_id，新Home工程不继承同basename旧媒体/时间轴。完成页消费保存后验证的result reference，ready核对实际project_id、输入指纹、cue摘要与版本；旧/取消/重复信号不改变当前任务。完整输入SHA每job一次，cache与project身份分离；见[ADR0089](../adr/0089-recognition-job-owned-results.md)。

显示短空白衔接（`timing.bridge_short_display_gaps`）在全轨空白之外，自 2026-10-10 起也补同一说话人在别人字幕仍在时 ≤0.5 秒的消失（`display_timing.short_gap_bridges`，不越过他人开口、不超过 5 秒上限、不动下一条开始）。FireRed邻域裁切标记`bounded_search_window`，不能以平均token confidence证明端点或同时发言。来源证据仅归属同speaker，显示尾部/bridge之后检查来源已分开的交接，共用下一条已有帧边界；未验证来源重叠保留待审。每阶段保存边界及monotonic时间，不以并行batch耗时累加冒充总耗时。

Frozen confirmed别名本地落实，英文规范大小写及数字原样，独立于可选联网。文字改长不按字数扩时间；派生ID映射原昵称span并标明非独立英文声学时间。审计分扫描、命中、替换和召回缺口。请求投影保留独立证据，分组批次保护ID、speaker与强制turn切点；正常短完整片段的本地结果标`local_fast`/`mixed`，缓存不冒充AI来源。

可选检索共享45s预算含准备、队列、重试、来源核验及清理预留；超时/晚回/未收终态不标已核验。`unknown_model`是不可重试配置拒绝，本任务同snapshot后批不重复发送；改模型或明确重试建立新预算。源码/冻结正常窗口各117门及实际13s压制通过，真实cold3三本地模型57cue已进入实际Studio；当前CLI/ACP拒绝选择Grok4.7，不能算同质量优化速度，仍由[本轮计划](../exec-plans/active/2026-10-06-recognition-identity-timing-terms-performance.md)记录外部限制。

新Home只在无现有timeline snapshot时依据实际decoded audio/已知video尾建立初始时长，未知video尾保守保留container。异步waveform是向上取整的显示缓存，不扩写已保存有效时长。FireRed/Qwen隔离Python用显式`-X utf8`，不能依赖会被`-I`忽略的编码环境变量；日志与UTF8 JSON分开验证，inprocess空捕获不能作为worker日志正确证明。

## 2026-10-05 当前独立候选：宽幅完成态与真实来源

本段覆盖下面旧日常完成页4:5居中、1120上限及窄次按钮的显示规则。最新完成页实际viewport约88%、导航下28逻辑px、字体30/22/15/16、主次共享三列18px间距/16px排距；三语与正常业务消费原recognition_outcome不改识别契约。洛克本次报告59处理记录/62字幕/采纳1/待审3与JDG31/32/6/11分别记录，不用GE ASR诊断证明洛克视频导出。自然实际DPR1.75与controlled1/1.25/1.5分列，没有新识别/API请求。

模型来源以实际独立raw记录和native词钟冻结范围为依据，不把Current、LLM或搜索当独立ASR票；大小写/模型别名归并不补造旧MOSS PID。源域和timeline投影不扩窗补满末词，unknown/partial/text gap保留；旧Qwen confidence=0默认、bool可用性、alignment不当真实声学置信度，明确numeric available零仍有效。最新115定向/37交叉、正常NEW48-source-r3 61主门+3真实面板通过；旧r6假0截图只作历史，本轮统一local-completion-bitrate候选验收。原48三路记录仍保全，缺局部投影不等于模型未执行或新缺失声部已恢复。详见[交付](../../releases/local-completion-bitrate-20261005/README.zh-CN.md)。

## 2026-10-05 当前完成页次级对称与主体平衡

三个次级按钮统一272×50、24横距、三列864，三语外框精确稳定，窄窗单列、四操作2×2；主次64、内部块距12。summary+两folds+cards+secondary完整主体上4/下5弹性，非滚动完整主体center46%–50%；普通底空162→86减少46.91%，最大化362→261减少27.90%。本轮用户新视觉目标替代上轮仅卡centre45%–58%，不是业务门放宽；状态、原信号/菜单回调、缓存/重试/保存/导出及31记录/32cue/6采纳/error0 warning1 review10保持。audit等待仅在步骤完成后起算；前轮异常不声称已确证因果。agy审美skill未恢复，普通CLI/provider保持。见[本轮交付与实际DPI](../../releases/local-completion-symmetry-20261005/README.zh-CN.md)，下面旧版间距/布局仅是历史。


## 2026-10-05 当前完成页版式

本轮仅完成页内容组件统一：主圆角12、小圆角8；任务与输出/日志两折叠入口各占完整行、标题左/箭头右、默认收起；主次区40逻辑px留白，次按钮横距24并窄窗逐行居中。业务仍使用既有recognition_outcome和原任务数据；31记录/32字幕/6采纳/0回退、error0 warning1 review10保持，未重跑ASR/API。下面并排折叠入口描述属于上轮版式历史，本轮覆盖显示布局而不改状态、重试、缓存、保存/导出契约。agy审美skill及有效流程已移除；普通CLI/provider与历史证据保持。见[本轮交付](../../releases/local-completion-layout-20261005/README.zh-CN.md)。


2026-10-05 完成页与DeepSeek分项状态：本轮仅采用2026-10-04 23:33:59原报告（31处理记录→32字幕、6处采纳、0回退），不混用此前Grok链。`recognition_outcome`统一核心交付、质量问题、可选搜索；`domain_term_search_failed`配置事件不再污染质量error或核心失败，warning1/review10保持。history原报告只读，内存派生缓存按模型版本失效；当前工程访问失败和历史保存失败分列，恢复有typed保存/重载/SHA见证。

完成页紧凑摘要→并排任务/日志折叠→有限宽度三张等权卡（导出、Studio、完成返回）→居中次操作，窄窗换列/滚动。单素材长文件名省略且完整tooltip，多素材按报告路径绑定全部目标。返回显式主菜单，不要求SRT，待保存或恢复的Studio内容先实际保存并确认，失败常驻提示。完成页全部分支移除压制入口，Studio视频导出保持。

本地确认词库与`enable_term_search`本次选项独立，后者默认关闭且不增加持久settings字段。实际搜索能力在请求前检查；DeepSeek普通HTTP无检索执行器时unsupported，不制造31个模型失败。成功polished缓存独立于搜索；真实检索回执+HTTPS来源才计核验。`completion_retry`沿原处理ID及服务快照只重试未完成文字/搜索范围，直接进入Studio差异预览，保护手工文本和模糊投影；不重跑ASR、不自动应用。见[ADR0086](../adr/0086-recognition-outcomes-and-optional-search.md)及[本轮计划](../exec-plans/completed/2026-10-04-completion-status-search.md)。2026-10-22：联网核验借用 polish 角色的服务；任务冻结的文字 AI 计划里没有 polish（文字校对关闭）时，`task_role_enabled('polish')` 为假，`term_search_capability` 返回 `not_configured` 并写明原因，不再调用会抛错的 `task_provider_snapshot('polish')`（[计划](../exec-plans/completed/2026-10-22-term-search-polish-off-and-window-drag.md)）。

2026-10-04 本轮原生身份（覆盖历史独立开关描述）：speaker_strategy.resolve以任务冻结models.primary_asr_backend派生MOSS/native。主页与工坊删除独立第四角色及旧两行，旧single/auto/Nemotron/ECAPA选择不控制新任务、不强换主ASR；MOSS只消费这次主转写返回，无额外调用。API/Qwen解析保留实际返回的speaker，未返回时保持合理单轨。任务新主稿cache策略primary-native-identities-v4；原ASR缓存不删除。
ProjectProfile.asr_config为实际三角色快照，角色摘要同步且手动参数差异标custom，保留方案名字。只有新project constructor运行native lane政策；原有人工合轨/改名不在load时重建。显式organize继续保存cue_origins/original_speakers，导出策略独立。真实MOSS短对话和洛克单人推理、生产合块/断句/保存/分轨导出2/1身份见本轮plan；没有声学确认真人身份声明。

## 2026-10-04 本轮真实使用修订

`caption_arbitration` 使用完整连续替换跨度，拒绝Latin/数字实体逐字投票、破损解码和句首不确定语气；原始三路文字由 `independent_input_evidence` 固定保存，后续融合稿不再成为独立一票。语气单位的不确定前缀与后方一致正文分开。Studio文本复核经 `cue_evidence_slice` 按原words的真实区间投影，排除不足cue时长30%的邻段，保持Latin整token；这是文本对齐，不能称新的声学字戳。无字戳的部分段不冒充已对齐证据。所有原工程ASR证据保持。

校对线复用结构化适配器，native Schema和兼容JSON本地校验分别标识；Wire仅紧凑主稿、非空独立证据与相关规范词，缺模型不重复主稿伪装独立支持。一分钟对白可共用一个受预算限制的批次；整个文字任务的queue/retry/split共享单一wall deadline，迟到响应不采纳。2026-10-10 起该 deadline 在任务开始时按“单次请求 total × ⌈批数/实际并发⌉”一次算定（`polishing.correction_task_budget`），校对并行线程不超过 `GLOBAL_PROVIDER_SERVICE.scheduling_capacity()`；`pack_items` 先试整批、再按指数搜索+二分找最长可用前缀，不再逐条重建请求。原因见[计划](../exec-plans/active/2026-10-10-polish-total-timeout-root-cause.md)。人工实体确认限定project_id和素材身份，source=user_confirmed，不计为模型听音。

新任务撤掉Nemotron/独立speaker模型；native Filetrans或MOSS保留原生标签和叠话，历史标签兼容读取。云Qwen只注册 `qwen-audio-3.1-asr-flash-filetrans`，旧工作空间/密钥/OSS只迁移所属角色，热词通过Filetrans vocabulary（适度weight2）与input.context传递。task_id获得即落盘，恢复先查询，结果本地保存并检查子任务；本地取消等待与远端CANCELED分别记录。MAI2.1未获当前OpenRouter映射，不启用旧分数或拼造ID。

本片新生产Filetrans真实task已完成7.116s，零aliases三canonical，14原生行/4speaker/0.08–56.19s；独立本地断句31cue逐字保持。人名和叠话仍须根据真实后续结果判断，不能把热词传入等同准确率已解决。AAC预滚SkipSamples解释实际56.213s与容器60.160s，禁止拉伸补足空范围。证据 `tmp/real-use-20261004/cloud-source-request-r1`，活动计划 `2026-10-04-real-use-entry-json-models-accuracy.md`。

本轮最终Grok生产全文：旧35与新31各一请求，35/31成功且0回退。r1 frozen全35 native schema、单low70.641s，3条S0pp进安全预览，其余删字拒绝；CLI权威success后终态清理returncode1，GUI正常0，不冒称CLI自然0。交付五处S0pp/Zhe仍记用户本片确认。普通词第30句“汇合”由全新Filetrans和46–50.4s新FireRed及连续语境支持，Qwen3仍“回合”分歧保留；不是确认专名或一致三票。新增55.730–56.190尾句保留Filetrans两个原生token及独立来源标签，历史原ASR/说话人保持。

2026-10-04 当前35cue续验：`mapping_is_confirmed`统一快照和存储/自动合并对旧人工记录的确认认定，显式false不提升；规范权威由TermResolver优先级结果统一投影到evidence和候选，低优先builtin小写不能覆盖人工写法，同级冲突仍拒绝。当前检索版本为glossary-context-recall-v6-canonical-authority，覆盖下方历史v5描述；仅相应文字缓存失效，ASR键保持。当前MOSS Borlin经独立证据仲裁Berlin→本地BerLIN已正确；另两处Sop/sop已送S0pp但原Grok首批超时，新selected2真实返回并采纳。全35新预览15成功/20回退与selected2成功分列，未据此升级折/So的声学结论。

完成页清空队列/启动失败同步清除旧SRT目录、目录action和i18n摘要属性，语言重绘不会恢复上次统计；工程载入异常在折叠外显示完整原因入口。audit按实际报告31处理段/35最终cue与AI/联网维度读取，不硬编码历史32/联网失败。当前根入口原生三卡/折叠/宽窄/状态/五SRT通过，终态回放而非新ASR；[交付](../../releases/local-completion-current-20261004/README.zh-CN.md)。

2026-10-04 瓦罗兰特重叠缺失追踪（仍开放）：当前原工程1599b398保全31段/32cue。原MOSS在10秒未建立第二声部独立行，12秒11.36–12.39与12.41–13.65串行；host_filter保留四标签，桌面SRT与工程一致。生产建段沿MOSS骨架逐行建立，FireRed `best_alternate_window`及`attach_qwen_review_evidence`只给既有段附着局部候选；其context中的“对/哇”没有独立speaker/时间行。原MOSS词时间为均分派生；FireRed邻域窗口clip到MOSS边界±80ms，不能仅以其交叠证明独立同时发声。见[原始阶段证据](../../archive/source-relocation-cleanup-20261116/README.md)。

MOSS/FireRed/Qwen/Whisper/SenseVoice分别对3个原混音窗和4个SepFormer流真实推理，共35个ASR输入job；另2个MOSS声学参考拼接（文字/性别/身份提示0），合计37job。原始返回、PCM SHA、连续原音与人工拼接时间域分列。新MOSS12秒窄窗有.93秒重叠，拼接复验仍出现身份合并；5模型词面不一致，ECAPA对原8参考的短流排名不稳定，没有可靠缺失台词。见[35输入对照](../../archive/source-relocation-cleanup-20261116/README.md)、[37输入及活动结论](../../archive/source-relocation-cleanup-20261116/README.md)。

Nemotron使用固定权重f667ed73/Transformers4b28d51：已有缓存5.18.0.dev0、hub1.32、tokenizers.23.1复制任务tmp三包overlay，不安装或覆盖venv；初次5.14不兼容失败保留。正确运行消费原实际56.2133125秒音频、无补尾，5620个10ms有效帧，78流式块保持speaker_cache，末213samples未评分，socket封网0尝试。12秒channel0/1≥.5连续11.52–12.53、≥.75连续11.69–12.51，支持重叠活动。两原S03参考共同dominant channel2，但10秒该通道低；channel0又同时覆盖S01/S04参考，匿名通道不能直接绑定原Sxx、性别或文字。短“对/哇”各自只有一高活动通道，未建立可靠独立身份，均未新增cue。见[活动逐帧](../../archive/source-relocation-cleanup-20261116/README.md)、[固定运行回执](../../archive/source-relocation-cleanup-20261116/README.md)、[最终限制](../../archive/source-relocation-cleanup-20261116/README.md)。

短ID准入为glossary-context-recall-v5-short-id-evidence / correction-edits-v6-short-id-evidence：模型必须向本次已发送的已确认无歧义规范词提案，同cue有完整有界MOSS名字及两条不同邻段重复ID；So了删除了后须全句精确等于仅规范ID后的MOSS原文。普通so/中文复词负例及跨speaker保护保留，单中文折→Zhe仅review_only/.50弱召回，当前两cue依用户确认进入人工保护副本。原真实DeepSeek提案经生产API解析/最终保护离线重放通过；没有新的线上成功返回声明。版本纳入已有polished键，ASR键不失效，97项回归通过。


2026-10-04 全31条追加验证：保全31段原ASR经相同DeepSeek角色真实两次校对，外部已读公开事实通过现有load_content_context→project_context输入任务上下文，独立于provider原生搜索；native unsupported_search31保持。So→S0pp只在任务私有快照由用户确认，整句删除了单列human编辑，品牌名/队名大小写单列公开专名审阅，不改模型安全拒绝或实际用户库。5项真实AI采纳、31逐条检查与32cue派生副本分列，未做新ASR/听音/源码变更。并行审计采集的请求/答案序号按消息结构/checked IDs/SHA关联，不假设同号。见[完成计划](../exec-plans/completed/2026-10-04-valorant-all31-reverify.md)。

2026-10-04 完成页居中补充：CompletionSecondaryBar 将审核左组、当前词库/更多中组、返回右组分别托管；宽栏两侧等stretch，中组紧凑居中，宽度门槛取较大侧组保证不挤压。窄栏左/中/右分行，中组中心继续对齐中间主卡、返回右对齐；不改变信号/菜单/显隐/任务状态。实际源码/冻结/根入口宽窄中心delta0、正常/放大原生验收通过。外部选手/比赛公开核验与原任务逐条网络结果分开，本轮0ASR/AI，31条历史未核验状态保持。[本轮计划](../exec-plans/completed/2026-10-04-completion-center-webcheck.md)

2026-10-04 真实瓦罗兰特链：人工重新添加 self-canonical 大小写更新既存记录及 revision，不再被 casefold 去重忽略；自动学习/导入保持既有人为规范。157 确认映射=81 规范目标+76 别名，分类不排除选手。候选完整 Latin token 的有界近形/0音形只供模型召回；op 不得命中 Sop 内部。只有模型返回、已发送确认候选及安全证据相符才允许 ID 补丁，短 So/混合中文跨度仍拒绝；采纳记录与 HTTP 成功分列，拒绝项标待复核。规范拼写/别名/修订和角色模型影响 polished/grouped，音频/VAD/MOSS/FireRed及 primary 不受词库改写影响。旧 RunOptions 重试固定其 snapshot；Studio 当前词库文字任务另有新 job。实际31条 canonical-only/2次 DeepSeek200 得5处 BerLIN/S0pp，折/So保留，未核验原音或外部资料；见[本轮计划](../exec-plans/completed/2026-10-03-completion-valorant-real-chain.md)、[ADR0082](../adr/0082-current-glossary-review-jobs.md)。

完成页从 QueueResult 按不同维度显示调用、回退、最终字幕、人工检查和联网结果；31处理记录与32断句字幕均保留。三个主题 accent 卡片等宽等高，窄窗换行；输出与日志分别初始折叠，日志分块渲染且保留用户滚动。无法搜索的服务不提供无意义网络重试，按当前词库重新校对进入 Studio 预览。此条覆盖下文历史“默认展开详情”和笼统“重试校对”的旧描述。

2026-10-03 术语执行链：RunOptions.glossary_snapshot_json 固定稳定 ID、修订与规范词/确认别名内容；运行时从同一快照加载并记实际证据，工程识别独立于 Home 开关/其他词库。terminology.TermResolver 在可选 AI 校对前及最终 editorial 后、断句前执行字面/最长/ASCII 边界规范化；冲突跳过、不做相似字/0-O 强制替换、保持幂等。Qwen 既有 context 输入带规范词，明确是提示而非原生热词，不给不支持的模型虚构热词参数。case-only 保持原词时间；拼写/长度派生映射写 terminology_normalization 收据，工程重开后继续要求声学依据复核，原始证据不覆写。426 在校对/断句/联网建库立即失败，不自动换模型。AI 显示与调用复用 asr_provider_snapshot，草稿通过保存 dry-run；详见[完成计划](../exec-plans/completed/2026-10-03-terminology-cli-effective-chain.md)。

2026-10-01 Mac首轮准备：模型工坊只开放SenseVoice CPU原生准备入口，其余本地模型显示具体未适配原因并禁用Windows安装路径。Mac准备复用生产下载源、revision/SHA、缓存、取消和真实worker自检；uv/Python/pip与8关键CPU wheel固定版本/hash，角色runtime仅在pip check、原生身份和真实模型自检后登记。frozen应用在正常GUI前分流专用准备子进程并freeze_support，POSIX组取消只结束自有进程树。当前未宣称Mac真实中文首页已通过；一次原生CI将以普通工坊按钮和Home Start串联，禁止注入识别结果或调用LLM。设备MPS与具体模型支持分开记录，默认CPU显示回退原因。Windowsrepair的无密钥TextAIPlan和剪切归属修复保持。

2026-09-28 MOSS显式身份：`apply_new_project_policy`与`candidate_snapshot`把明确MOSS与Nemotron/原生身份一样保留为待确认角色，不再按≤10次阈值自动并成单轨。此条覆盖下文旧低频默认整理策略；人工整理仍可单独执行。`speaker_source=single`保持关闭，独立任务可明确覆盖为MOSS；非MOSS主稿的显式MOSS分支不限于API。worker缺失标签明确报解析失败，数值0有效；主稿缓存依赖含`explicit-identities-v3`。`speaker_identity_stages`记录启用/选择/实际后端、job_id及解析/合并/主稿/最终字幕有界身份计数，配合既有task-input音频SHA与缓存事件。真实48秒原始13段S01=5/S02=8，源码任务最终21字幕S01=7/S02=14，工程/UI/导出保持两身份；显示名S00/S01不是身份ID。详见[验收计划](../exec-plans/completed/2026-09-28-moss-cue-edit-paging.md)、[ADR0077](../adr/0077-explicit-cue-targets-and-speaker-identities.md)。

2026-09-28 Nemotron同素材审计：保持已固定权重`f667ed73`与Transformers`4b28d51`，真实12–60秒样本中生产流式与官方流式近逐值一致，官方离线与流式活动帧分歧4.25%但19条冻结字幕归属一致；MOSS两身份与Nemotron三个活动通道有差异，**无人工标注，质量缺陷仍开放**。不能从接口通过/显示名/轨道数推断准确率。worker回执增加版本、输入PCM SHA/样本数、67块有效长度/形状/缓存连续性、编码器80ms与输出10ms；末尾10ms无流式特征输出显式记录，禁止套Studio帧率。归属产物按冻结文本hash独立保留。新未知身份为UNASSIGNED/待确认，不作为S00；没有换模型或调整质量阈值。详见[真实阶段证据与限制](../exec-plans/active/2026-09-28-universal-tracks-speaker-quality.md)。

2026-09-28 配置/保真：工程打开和主页恢复只读方案书签；显式应用才写设置。RunOptions 捕获设置，polish/group 各持角色快照；完整角色字段优先于全局 AI 服务，缓存带角色/说话人/规则版本。旧设置缺失角色时在加载阶段按已存服务迁移，避免默认值冒充明确选择；显式空端点保持空以便正确诊断，不自动换模型。ASR→对齐/仲裁→独立校对→editorial数字格式与重复保护→只选原文跨度的断句→清理/时间量化→最终内容与数字序列校验→工程/显式导出；新增 corrected-before-editorial/grouped-before-final-timing 阶段证据。数字偏好仅作用新识别，回执写 caption_arbitration，无 schema 迁移。详见[ADR0075](../adr/0075-task-role-snapshots-and-numeric-events.md)。

2026-09-27 安装版真实准备链：工坊→托管工具/Python→角色运行库→共享生产下载器→固定revision文件SHA→`validate_prepared_model.py`正式adapter/worker→readiness回执。文件齐全/import成功不构成可用；回执绑定代码/安装根/模型契约/runtime/设备。主环境、MOSS、FireRed LLM、GLM、Canary、Nemotron保持隔离；Canary tokenizer独立锁定为辅助资源，避免隐式再下载基座权重。Nemotron父子进程均显式UTF8，复用共享下载器。OS句柄锁退出即释放；健康文件逐SHA复用，分片URL/大小/SHA/布局身份一致才恢复。r9宿主12/13本地条目通过最小真实任务，16资源下载通过；Omni在原生Windows仅权重可用，依赖/推理BLOCKED并在界面显示。来宾仅SenseVoice CPU闭环已测，不外推GPU模型。见[ADR0073](../adr/0073-managed-model-preparation-and-bounded-dialogs.md)和[逐模型证据](../reports/archive/2026-09-27-installer-models-small-screen-qa/README.md)。

2026-09-25：有效说话人策略由共享 resolver 读取当前 models/方案，普通任务 RunOptions 固定选择，Studio可仅本次覆盖。安装、启用、运行分别显示；Nemotron真实独立worker回传加载/分析范围，按统一音频匹配字幕后写入实际任务元数据。失败保留正文/时间，结果标为待处理。匿名及S00不默认归主播或背景，审阅可逆且保存分轨。源码与冻结包实跑18秒/1799帧/非缓存通过，MODEL生命周期与worker实际状态一致，关闭不派发；复杂多人质量未据此签收。FireRed作为主转写现在正确将标准ASRResult经既有flatten_segment_tokens转入参考分段，不改变结果schema。最终冻结身份46项本地闭环通过，进程正常退出。详见ADR0060及本轮完成计划。

2026-09-24 本轮实施：Nemotron已在固定私有Python3.12.13/torch2.11.0+cu128/Transformers固定提交完成18秒真实本机人声推理；最终冻结工坊新装v6、1799帧CUDA输出和关闭重开通过，不能据此推广所有Windows/GPU兼容性。工坊新增本地样本选择和模型加载/人声推理分层。词库新增快速采集、AI小批评估、重新联网核对；来源/缓存/实际模型分别计数，刷新保留词条身份，未核对别名不并入可靠别名。最终冷/热/刷新4/0/4次真实请求；28词小批AI实际调用1次后空闲超时，model_reviewed=0，不能称AI补充完成。verified_names统计去重名称2034，verified_source_entries单列资源键2166。详见当前实施计划。

2026-09-24 新后端接入：`asr_api_process`沿用任务内端点/设置快照，owned worker按精确模型ID分派Spark V2 WSS、Qwen3.1 Flash HTTP/SSE、Filetrans异步作业。`cloud_asr_jobs`以统一音频指纹/端点/账户摘要/说话人策略复用已完成块或task_id；受理未知不重提，时间边界只转一次。`nemotron_diarization`在任意主ASR和所选对齐之后消费同一shared_audio，独立连续cache、保守词/句合并，npy概率独立落盘；无模型/环境在上传前拒绝。关闭说话人分析不再因主稿MOSS强制沿用主播筛选。当前仅本地契约验证，真实模型质量/服务可用性未签收。见[ADR0058](../adr/0058-independent-speaker-and-native-asr-jobs.md)。

术语完整建库使用统一outcome区分新候选/已核对范围无变化/部分完成/无有效内容/阻塞/失败；成功来源24小时检查点需标明时间与范围，过期降级待核对，失败冷却不跨新任务永久保留。Minecraft另有官方Java语言资源JSON采集，逐级SHA1/长度校验，不绕过受阻社区站点；结构化实体类型不等于全部生物，具有对应刷怪蛋键才归生物。未知结构/机制/别名分母不报完整。

2026-09-23 发布阻断修复：ProjectProfile 的可选 `llm_config` 保存完整非密钥 polish/group 端点与 unified/use_ai_grouping。切换先验证、一次落盘，再刷新全局 runtime 与 UI；旧 model-only 方案不跨 Provider 回灌。端点发现/检测/登录/连接回调按身份与代次丢弃迟到结果。词库映射抛出真实存储错误，批量回执分别记录 added/duplicates/failed/history_saved；失败候选与显式勾选保留。见 [ADR0055](../adr/0055-release-blocker-ownership-and-resource-boundaries.md)。

2026-09-23 工坊说明层：安装健康仍由 `ModelRegistry/ModelRecord` 管理；`WorkshopModel` 保留能力与 adapter 绑定并增可选 `model_type`。纯数据 `model_task_metadata` 的 `ModelTask` 定义任务、指标、输入/处理/输出、已有文本要求、独立转写能力、对齐场景；`ModelCopy` 定义定位、适用、限制、流程说明与优势。pipeline review 角色不会把 Qwen3-ASR 变成纯文本模型。卡片和详情共同消费任务语义；纯英语模型显示有来源的英语指标，对齐固定对齐场景，缺数据隐藏空条。旧 `model_benchmarks` 数字/来源/估算及 `model_evaluation_metadata` 官方数据继续独立，不改识别管线、下载或用户 schema。

2026-09-21 日志语义：配置/环境检查不代表模型执行。通用审计阶段使用 `MODEL_STAGE_ENTERED`；非MOSS主稿使用实际backend的 `MODEL_PLANNED` 和 `MODEL_RESULT_AVAILABLE`。`asr._run_isolated_asr_worker` 仅在真实Popen成功后记录 `MODEL_STARTED`，附真实runtime、entrypoint、PID、model/backend和role；未确认加载时 `loaded=null`。缓存命中不伪报worker启动，汇总同时区分entered/started/completed。封面模块仅使用冻结帧和本地图片，不调用该管线；本轮日志回归均离线。

2026-09-20 本轮默认策略：非 MOSS 主识别统一为 `single` 编辑轨，原生接口标签只保留为证据；不隐式启动 MOSS/ECAPA。原生标签分离、ECAPA、MOSS、Filetrans 均为显式高级选项，新偏好键不恢复旧 auto 分离设置。显式分离时以完整原始任务去重发言数严格 >10 为主要候选，其余保留字幕并归一个游戏背景声组；短样本统一轨。人工主要/主播优先。整理、合并、身份删除及恢复复用最新人工文字/样式，可一步撤销。详见 [ADR0047](../adr/0047-editorial-speakers-range-and-frame-snapshots.md)。先前默认 auto/ECAPA/MOSS 策略已被本轮替代；原生标签仍不是真人身份结论。

2026-09-16最终独立包0108cca验证：原任务同路径空工程→完整1127条交接、正常编辑保存、新进程重开、实际原生播放通过；恢复副本幂等。源码真实GPU前74秒首批48.407秒显示临时证据，worker52.096秒退出，非等全部结束才显示；该探针只启动stage4，不能当整任务百分比或API重叠证明。FireRed整片batch1旧209.581→新208.084秒、结果hash完全一致；batch2 146.362秒但3窗口文本变化，默认仍1。完整外部API比较用户跳过；旧CPU/RSS测量无效。冻结stage9旧离线模拟契约不兼容仍失败，证据保留。

2026-09-16识别交付修复：可选stage6显式skipped；degraded_success与成功共用工程交接，stage11包含工程落盘。Studio热缓存以路径+文件身份校验，避免同路径后台写入后仍显示空对象。报告恢复以原工程优先，恢复副本由报告hash寻址，不覆盖后续编辑；完成页提供恢复入口。API音频转写现在拥有独立进程、有界HTTP队列与取消后的子树退出。API与独立FireRed可通过原parallel_gpu_asr开关重叠，准入观察GPU/CPU负载、显存及RAM；强制对齐与全文处理保留文字依赖。实际API重叠比较本轮按用户要求跳过，不能宣称完成性能验收。FireRed默认batch1完整覆盖80窗口；实测batch2虽快但存在文本差异，未设为默认。批次进度发布真实临时文本、稳定ID与音频范围，最终字幕仍经全流程汇合。

2026-09-15 CLI 预算收口：provider_input_budget 分开记录输入字符/UTF8、序列化大小、输入与输出 token 预留及经过 processes.canonical_subprocess_command 的实际 Windows UTF16 命令长度。Grok prompt-file、agy 单 user event stdin、Codex stdin 复用 CLIProvider 进程边界。broker 每个 CLI 请求独立适配器进程/诊断状态，Windows Job Object 绑定进程树，退出后清理短输入目录。polishing/grouping 按最终 messages/schema 装箱，整条异常仅局部回退，子批次沿原外层并发池顺序执行，共用线程安全重试池。polish-v32 / correction-edits-v3-coverage 要求完整同序 checked_ids，版本化失效旧成功缓存，不删除旧数据。成功子批次独立复用、取消后不得写入阶段或批次缓存。联网必须有完成的搜索工具结果及逐条检查ID；候选引用当前完整证据，保留全局频率而不重复抄上下文，全局合并拒绝矛盾映射。百炼由同一HTTP边界使用同host/模型的官方DashScope来源元数据，不把模型自述当检索证据。核验/校对汇总写入报告与既有 generation_metadata，完成页默认展开并提供复用成功工作的重试。真实Grok正常UI完成6批搜索与6批/96条校对，保存新进程重开通过；失败重试复用全部已成功校对，详细证据见本轮计划。

2026-09-10追加：caption_arbitration按cue中文字符做最小编辑对齐，将FireRed/Qwen双路局部支持与争议首字分开。原短同音安全规则保留、数量不自动替换；候选/时间/对齐/来源/理由经SpeechSegment进入asr_evidence。模型刷新不能覆盖studio_state.manual_caption_text。文本共识不等于声学验证，详见ADR-0023。

> 深入转写/仲裁/断句/输出时读本文。总览见根目录 `ARCHITECTURE.md`。
> 本文事实源：代码 + 2026-08 各轮工程报告（已归档于 `docs/reports/archive/`）中仍被当前测试锁定的部分。

## 运行入口与队列接口

2026-09-10人工确认修订：`select_host_speakers`的`MOSS_HOST_MIN_SPAN_RATIO`从.80改.60，只控制自动候选的全片持续跨度；日志记录`raw_moss_label`、`timeline_span_ratio`、`candidate_min_span_ratio`、`identity_confirmed=false`。人工恢复不经过跨度/段数/FireRed/host_priority/置信门或旧人数提示，不因其它未确认候选阻断已选标签。原始缓存speaker不改，独立显示编号持久化于speaker_recovery.display_labels。

**2026-09-10 候选恢复**：Stage 5 前保存完整 MOSS 原始段至任务 context，输出工程时写入既有 generation_metadata 字典。AUTO=0 保留原含义；多个持续标签需要确认，筛选结果不是真人身份结论。Studio 从报告指向的缓存核验媒体身份后可导入旧候选，人工选择仅恢复后续字幕轨道，不调用 ASR/声纹/Provider。已有 S02 文字与样式复用，仅在原始声学证据支持时缩短显示尾巴。最终时间保护还在 final_timing 缓存回调之外执行，使旧缓存命中也经过同一安全门；不改变缓存签名体系。见 [ADR0022](../adr/0022-moss-candidates-and-display-timing.md)。

**2026-09-10 Stage8/9配置所有权**：任务开始由`service.run_media_queue`解析active profile为不可变`ProviderSnapshot`并存入`RuntimeContext`。Stage8、Stage9、预检、可选二轮校验与grouped缓存消费同一指纹；不能重新读取旧flat settings或默默改走CLI。HTTP只有真实批次请求，无额外readiness请求；快照请求queue预算不消耗connect/read_idle/total预算。新grouped缓存仅收逐字符/边界验证AI结果，整阶段按signature另存，保留旧缓存。参见[ADR0021](../adr/0021-asr-provider-snapshot.md)。

```text
2ByteASR.bat / 2ByteASR.exe
  → quick_start.py                （环境探测、启动跟踪、PySide6 主窗口）
  → twobyteasr.app.ui.MainWindow      （PySide6；tkinter 仅作启动失败兜底弹窗）
  → twobyteasr.recognition.service.run_media_queue   ← UI 与字幕核心之间的唯一队列接口
  → moss_firered_pipeline.process_media  （11 阶段媒体流程）
```

**边界规则（不可破坏）**：`service.py` 是 UI 与字幕核心之间唯一的队列接口。未来更换界面必须继续调用服务层，
不得从 UI 直接调用模型或字幕规则。UI 只消费 `PipelineEvent` 结构化事件，不得解析控制台文字判断状态。

## 模块职责（转写/文本核心）

| 模块 | 只负责 |
|---|---|
| `twobyteasr/recognition/service.py` | 队列、取消、失败隔离、覆盖策略和结构化事件（headless 编排） |
| `twobyteasr/recognition/run_context.py` | 每批任务唯一的 `RuntimeContext`、作用域与旧变量兼容镜像 |
| `moss_firered_pipeline.py` | MOSS/FireRed/声纹组合及 11 阶段媒体流程（根目录大模块，冻结历史布局） |
| `twobyteasr/recognition/pipeline_runtime.py` | 通用并行调度、最终阶段调用顺序、事务输出与报告收尾 |
| `twobyteasr/recognition/asr.py` + `asr_schema.py` | FireRed-AED 与 Qwen3-ASR 文字证据；结果 schema 契约（见下） |
| `twobyteasr/recognition/model_execution.py` | 已知模型 ID 别名与实际事件归并；阶段进入、进程启动、结果完成分别保留 |
| `twobyteasr/recognition/asr_source_evidence.py` + `cue_evidence_slice.py` | 独立原始文字按 cue 的不可变来源引用/范围投影，保存局部覆盖与范围未知语义 |
| `twobyteasr/providers/temp_audio_storage.py` | OSS 临时音频中转（Qwen filetrans 专用）：上传/V4 预签名/删除/连通测试/>48h 清理；凭据只走 DPAPI，预签名 query 进日志必须 `?[REDACTED]` |
| `twobyteasr/subtitle_rules/correction.py` / `correction_safety.py` | 校对门面、多 ASR 共识、数字保护与编辑裁决 |
| `twobyteasr/subtitle_rules/polishing.py` | 云端受限校对（只读提示词约束：不改说话人/时间戳/词序） |
| `twobyteasr/segmentation*.py` / `grouping.py` / `cue_cleanup.py` / `text_rules.py` | 断句、对齐、孤字清理、文本规范 |
| `twobyteasr/glossary/domain_terms.py` / `glossary_*.py` | 游戏术语发现、多词库合并、学习候选（仅从稳定人工编辑学习） |
| `twobyteasr/subtitle_rules/timing.py` / `output.py` | 时间轴量化、最终校验与 SRT/TXT/分轨/复核轨输出 |
| `twobyteasr/recognition/cache.py` / `reporting.py` | 媒体身份与阶段缓存（签名含影响输出的参数）、任务报告 |
| `subtitle_core.py` | 兼容门面：共享只读常量与旧公开 API；**新算法不得放这里** |

## 性能依赖图

```text
统一 16k 音频
  ├─ MOSS（GPU，完整任务单上下文） ─┐
  ├─ FireRedVAD（CPU，与 MOSS 并行） ─┼─ 主播主稿
  └─ FireRed-AED（GPU） ───────────────┘
          └─ Qwen3-ASR（与 FireRed 并行，VAD 短块 batch=8；API/本地 1.7B 可选）

主播主稿 → 云端模型受限校对 → 云端模型全文断句 → 本地时间轴保护 → 事务输出
```

MOSS 与 FireRed/Qwen 不全部重叠运行：四个 GPU 负载同跑虽未超 14GB 显存，但争用使墙钟时间比两组顺序更长
（结论以真实墙钟基准为准，不做纯单阶段速度优化）。

### API 主力的两种时序语义（三十六/四十轮）

- **短块通道**（openrouter_word/azure/openai/dashscope 同步协议）：FireRedVAD 先行 → 10s 短块
  （切缝不互 pad，gap>1s 不合并）并发转写，块内 verbose_json 段/字时间戳展开为行。
- **filetrans 通道**（dashscope_filetrans，四十轮）：**整段上传**用户 OSS（`asr-temp/{日期}/{uuid}`，
  无本地文件名）→ V4 预签名 URL 提交异步任务（submit≠完成，轮询到终态）→ sentences/words ms→s
  转 verbose_json 同构结构复用同一行展开（speaker_id 继承三十八轮语义）。主力缓存签名含协议
  （`vad_10s_v3`+`api_protocol`），两语义不互访缓存。
- 不变量：临时对象成功/失败/取消都删（取消先尽力 cancel 云端任务）；Qwen 只收预签名 URL，
  绝不收 OSS 凭据字段；filetrans 退出增量主力集合（与 API 短块一致，全量先 VAD）。
- **连接探测 URL 端点剥离（四十二轮）**：ASR 设置保存的"API 地址"是**完整转写端点**
  （如 `…/api/v1/audio/transcriptions`）；`llm_config.models_url()` 做 `/v1/models` 探测前
  必须先剥掉已知端点后缀（`/audio/transcriptions`、`/transcriptions`、`/transcription`、
  `/chat/completions`、`/responses`、`/embeddings`）还原挂载点，否则拼出
  `…/audio/transcriptions/v1/models` 404（用户实录 MAI"连接失败"根因；转写本身正常）。

## ASR 结果 schema 契约（P9A-R7.2 起冻结）

- 转写结果走 `asr_schema.py` 的显式 schema；FireRed 证据与 Qwen 复核各占 canonical 计数，
  不允许管道中途静默吞掉一路结果（历史 bug：frozen Qwen 在 finally 中吞结果）。
- 四个根文件 `quick_start.py` / `subtitle_core.py` / `moss_firered_pipeline.py` / `auto_asr.py`
  通过构建 ID 互相校验一致性（启动横幅形如 `2026.08.10-v7.18-asr-result-schema-v2`）。
  改任何一个文件的契约时必须同步四文件与横幅版本。
- 会话复用：同一队列内本地 ASR 模型（Qwen3-ASR）会话懒加载、跨素材复用、队列结束统一释放；单素材不保留。

### 2026-10-05 模型执行回执与逐 cue 独立来源

本轮 GE_vs_EDG 案例的执行状态根因是 `_model_stage_summary` 按原始大小写键汇总：阶段使用 `firered` / `qwen3-asr`，worker 使用 `FIRERED` / `QWEN3-ASR`，同一次实际启动与完成被拆成两行。现在 `model_execution.canonical_model_id` 只归并明确的模型别名，`summarize_model_events` 统一供 `_model_stage_summary` 使用；未知部署 ID 原样保持，术语的大小写不参与此规则。不同实际 review backend 继续独立，不能把 Qwen 角色名称当作所有后端的模型身份。

`MODEL_SELECTED` / `MODEL_PLANNED` 表示选择，`MODEL_ENVIRONMENT_READY` 表示环境检查，`MODEL_STAGE_ENTERED` 表示进入阶段；只有真实 `Popen` 后的 `MODEL_STARTED` / `asr_worker_started` 表示已启动进程。`asr._run_isolated_asr_worker` 与 MOSS `_run_streaming_worker` 均记录实际 PID、runtime、入口及退出码。`MODEL_COMPLETED` / `MODEL_RESULT_AVAILABLE` 表示结果可用，可以来自已有缓存；它们不能反推 PID 或补造 started。历史 MOSS 成功结果但缺启动回执仍为 `completed=true, started=false, worker_pids=[]`；未知置信度保持 `None`，旧 Qwen 默认零值不解释为模型失败或已测零置信。

新增截图复审发现QC置信度旁路尚未闭环：NEW48末句三路hypothesis的confidence均为None，段记录confidence约0.78、FireRed alignment约0.889、Qwen旧占位0；`studio_qc._confidence_values` 仍遍历含confidence的键，把旧占位和availability布尔false纳入数值0，导致面板“主识别置信度约0%”。原始证据提取的None不能自动覆盖该QC路径；窄修需区分字段语义/已知数值与可用性，排除未知占位同时保留真实置信度0，并由正常GUI拒绝虚假0%提示。此前来源范围/面板结果仍保留通过事实，不等于此新置信度门已通过；source NEW48-r3、service-r10及最终r7候选待验，r6七组GUI只保留中间证据。

逐句复核入口 `asr_source_evidence.cue_source_hypotheses` 优先读取 `caption_arbitration.independent_input_evidence` 中固定的原始三路文字，兼容旧独立转写字段；`Current`、融合稿、`final_text`、`alternate_text`、FireRed LLM 修订和术语/网页资料均不成为新的独立一票。同模型别名或重复回执去重。实际云端 ASR 身份从冻结的 `generation_metadata.models` 读取，显示为 `asr-api:<真实模型>`；未知云端 ID 不补作本地 Qwen3-ASR。`studio_qc.model_evidence` / `review_candidates` 以逐来源观察建立候选，只有相同规范化口述文本合成同一候选卡；一张卡可同时保留 MOSS、FireRed、Qwen 三个支持者。真实字词分歧即使编辑距离很小也保留独立候选和人工检查，数字读法比较复用 `normalize_spoken_text`。

范围依据同样属于证据：`attach_qwen_review_evidence` 保存实际复核窗口至既有 `caption_arbitration.source_coverage` 扩展，`correction_safety.apply_reference_consensus_corrections` 在裁决后保留该记录。源域 cue 使用 `slice_evidence` 与原 `words` 投影；剪辑后 `_timeline_row_observations` 使用 `studio_state.caption_timeline` 中真实 native word-clock 锚点、`evidence_ref` 和冻结 `source_start_ms` / `source_end_ms` 找回原始时间，再投影至当前 cue。不得按字符比例铺满 cue、补齐真实空档或扩大冻结范围；没有 exact native 词时钟时保留范围 unknown，移动/合法 ripple 仍按已有真实证据映射。不能直接用剪辑后的毫秒去裁原音频证据，也不能把 split 父级/merge 相邻引用的来源取并集当作每个字都有三路覆盖。无可证明字范围的邻段只保留 context，文本对齐不冒称新的声学字戳。

**2026-10-27 空格分词语言**：字幕自带的强制对齐记录（`cue-align:<id>`，有 `cue_alignment` 字段，`text` 就是当时的字幕文字）只给时间，`_observations` 不再把它当主识别模型的一票（以前英文、俄语字幕会被拼成「同一句两遍」而报多模型冲突）。`slice_evidence` 对含词间空格且没有中日文字的转写按原文位置取片段，保留空格；词时间文字与转写一致时一一对应，不受 512 字上限；传入 `caption` 时，字幕的词在转写里恰好出现一次、与时间切片重叠、两端偏移不超过字幕词数，就取这段（只按文字，不产生时间）。同一模型多段用 `join_pieces` 接，非中日文字之间加空格。工作台 timeline 域里，收据的词来自对齐记录时，用它已证明的时钟定位同一任务时钟的识别行；整行上下文回退只留给字幕自己的词来源。中文结果不变。

`coverage_summary` 分别返回累计独立模型数、每个局部跨度的真实模型集合与 `minimum_count` / `maximum_count`。时间 `spans` 与规范化文字范围 `text_spans` 分开：后者只标明原始文字投影实际覆盖的字符区间，不产生声学字戳；全文最小覆盖同时受二者限制。时间窗三路完整不能代表当前整句三路完整，投影遗漏的末字/末词仍保留零支持区间及检查理由。`Current` 是待检查文本，不参与独立模型投票；来源互相分歧、当前文字与来源差异、已知当前文字投影缺口分别统计。

`format_model_evidence_coverage` 与 `studio_review_ui` 区分同文、分歧、局部/分段覆盖、真实单源和“来源信息缺失／待恢复”；唯一候选数量不代表来源数，三路存在也不代表三路同文。`review_evidence_coverage` 只按已知 whole-cue 最小覆盖数计重叠，并独立统计 `PARTIAL_SOURCE_COVERAGE` / `UNKNOWN_SOURCE_COVERAGE`。`cached_review_risks` 不再回退到历史序列化 QC 统计，正常 Studio 启动的分块扫描提供当前运行期统计；原字典、人工审核状态与文字不因只读检查或保存被改写。保存/重开沿现有 `asr_evidence` 和 `caption_arbitration` 字典保留原数据，不增加工程版本或结果 schema 迁移。

真实只读工程最新回放 [evidence-replay-r4/replay.json](../../archive/source-relocation-cleanup-20261116/README.md) 为当前 GE 工程43 cue / 50条原 ASR 记录，与原任务报告的48最终 cue 不混用。当前逐 cue 覆盖 `(minimum, maximum)` 为 `(3,3)` 5条、`(0,3)` 37条、`(0,2)` 1条；missing=0、partial=38、范围 unknown=11、原始模型文字分歧=26、当前或模型文字差异=29、已知当前文字投影缺口=2，分类可重叠。旧r2的35条名义全文三源覆盖来自字符比例补满空档，保留为历史结果，不作最终统计。cue35 从当前36491–37891ms找回原 segment37 的47350–48790ms，MOSS/Qwen的 `stu` 与 FireRed的 `stw` 分歧保留；cue36的原Qwen文本 `pandaman也收掉了` 没有末尾 `stu`，不能补造支持。保存重开后原证据与投影观察均相同。旧任务 FireRed / Qwen 启动PID为120312 / 119404，MOSS缺PID如实保留；此回放不发起ASR/GPU/API请求。

保留的真实识别阶段结果经生产 `create_studio_outputs` 新建独立48 cue 工程，再实际执行正常 `ensure_independent_captions` 并保存timeline；[recognition-to-new-project-r4/result.json](../../archive/source-relocation-cleanup-20261116/README.md) 18项检查通过，范围为零新推理、零网络、离屏字体测量及真实工程构造/保存。hydrate前源域三路观察各48、全文三源4/局部44/unknown0；正常timeline局部观察MOSS48 / FireRed47 / Qwen48、partial44、unknown7、可信全文三源重叠0、已知minimum为0的41条、missing0，原始投影分歧29/当前或模型差异31/已知文字缺口2。7条unknown缺少可证明完整范围的exact native词时钟；cue23的FireRed文字无法投影到当前所选词范围，所以缺一条局部观察，原50条证据中48条三路原文字典仍完整保留，不能解释为模型未执行。

末句“他会遇到一个什么样的情况”的正常timeline投影仅覆盖前10个规范化字符，Current保留12字、minimum0、temporal minimum3、模型互相分歧false但review=true，末词“情况”不能因时间窗完整获得支持。cue3虽一张同文卡保留三路支持，真实scope2570–3590ms相对当前2567–3683ms仍为partial。正常源码入口 [recognition-new48-source-r2/result.json](../../archive/source-relocation-cleanup-20261116/README.md) 61项主门及 `asr_evidence_ui` 3个实际面板通过：同文卡仍显示局部0–3路、真实模型分歧保留候选、cue48当前12字与三路前10字分卡且末词无支持。此窗口零新推理/模型调用；新增QC置信度旁路门及最终r7候选同门仍待验。此前GUI扩窗误标full/noReview以及r3源域15项、旧109项回归保留历史，r5/r6只保留中间构建。

本项源域/timeline窄修后11组离线定向回归全部重跑，共111 passed，各文件独立进程执行，未运行全库：

| 测试文件 | 通过数 |
|---|---:|
| `tests/test_model_execution_evidence.py` | 4 |
| `tests/test_cue_source_coverage.py` | 21 |
| `tests/test_studio_qc.py` | 16 |
| `tests/test_studio_review.py` | 7 |
| `tests/test_p9a_design_system.py` | 7 |
| `tests/test_p8c_r4_review.py` | 6 |
| `tests/test_p9a_r6_media_asr_truth.py` | 11 |
| `tests/test_cancel_and_qwen_gate.py` | 4 |
| `tests/test_independent_evidence_counting.py` | 27 |
| `tests/test_cue_evidence_slice.py` | 4 |
| `tests/test_p8c_r6_closure.py -k 'review or qc'` | 4（其余 4 deselected） |

命令格式为先设置绝对 `TWOBYTEASR_TEST_ROOT` 和绝对 tmp startup trace，再运行 `& .venv-main/Scripts/python.exe scripts/isolated_pytest.py <测试文件> -q`；closure 追加 `-k 'review or qc'`。相对隔离路径会在导入前拒绝。测试包含真实 cue35/36 夹具 `tests/fixtures/ge_edg_20261005_cue_evidence.json`、实际新48条正常timeline末词缺口、真实词钟范围/移动/ripple、当前文字非模型票、旧QC缓存及保存重开；21项来源回归见 [timeline-tail-final.log](../../archive/source-relocation-cleanup-20261116/README.md)，其余10组见 `timeline-final-0/1/2/4/5/6/7/8/9/10.log`。交叉三文件37项也在窄修后全部重跑：`test_independent_caption_ripple.py` 17、`test_cue_word_alignment.py` 10、`test_terminology_studio_preview.py` 10，分别见 `timeline-ripple-reg.log`、`timeline-word-reg.log`、`timeline-final-3.log`。Qt 用 offscreen；这些通过不等于正常 GUI 或冻结候选 EXE 已通过。正常真实工程 UI 审计入口为 `asr_evidence_audit.review_ui_checks`，必须由外层正常启动/媒体就绪验收串行执行。

初测失败单列：完整 `test_p8c_r6_closure.py` 首轮有4 failed / 4 passed，其中本项跨cue context语义已修正并在上述子集中通过；剩下旧provider自动换模型及两个external audio-clock用例尚未做准确before回跑，不能仅据实现未改就称基线已证实。`test_speaker_task_closure.py` 的3个Nemotron用例因已退役模块import失败，before快照与当前源码均无该模块，但未把该文件整轮before回跑计作通过。主任务另已用before证实grouped-child缓存用例同样失败，证据 `tmp/five-fixes-20261005/baseline-grouped-cache.log`；它不在本项111 passed内。timeline窄修最初两个断言要求字符比例填满27ms真实空档，后改为保留三模型及partial；移动新增回归最初读取hydrate前的旧cue对象，后按id取得当前对象。这些失败和修订保留原日志，不构成全库通过或历史缺失回执已经恢复的声明。

## 修改边界（长期约束）

- 模型阶段只返回证据，不直接写最终字幕文件。
- 云端模型不得改动说话人、时间戳或原文字序；本地保护失败时回退 ASR 原文。
- 会改变模型输出的参数必须进入对应缓存签名。
- 新增并行必须有串行回退，并验证真实墙钟时间。
- 性能开关入 `twobyteasr_settings.json` 并写入任务报告快照。
- `RuntimeContext` 是每队列唯一事实源；`subtitle_core.py` 的 `RUNTIME_*` 同名属性仅为旧入口兼容镜像，
  新代码不得从门面复制这些可变值。

## 主稿去重与断句可用性不变量（2026-09-03 召回质量轮起）

- **同说话人重复段必须在主稿入口剥除**：`_drop_redundant_cover_segments` 的全有全无
  分块去重之后，`_strip_partial_duplicate_covers` 再按“同说话人 + 时间重叠 ≥0.25s +
  LCS≥6 连续字 + 映射时间与短段相邻（≤10s）”逐对剥掉长段被短段覆盖的字符区间；
  ≥85% 被覆盖时长段整段删除。漏剥会让下游同说话人 cue 碰撞被 `normalize_cue_times`
  推成 0.35s 阶梯串（当单实测 42.9 字/秒）。新增去重形态必须补
  `tests/test_recall_quality_round.py` 的真实形状案例。
- **断句批次上限与预算**：`GROUP_API_BATCH_MAX_CUES=10` /
  `GROUP_API_BATCH_MAX_CHARS=1800` / `GROUPING_API_TIMEOUT_SECONDS=120`。
  数字boundaries协议保留。快照默认connect10、read_idle120、total120、queue120秒，分开计算；诊断场景另设90秒取消。当前实证不能将102字批次失败归因为回显过长。
- **管线内一切 LLM 调用点必须按传输分派（2026-09-04 起）**：CLI 账号会话
  （grok_cli/antigravity_cli）及HTTP在Stage8/9统一由快照绑定`provider_for_stage` broker；HTTP适配器仍用兼容协议。其余调用点保留既有路由。现存调用点清单：polish 主体、
  全文断句、**联网全局术语表决（domain_terms）**、**断句二轮校验
  （validate_grouping_boundaries_with_llm）**。新增调用点照此分派，否则登录
  用户会在识别收尾报“缺少 API 密钥”整轮作废（t=0 预检只覆盖已分派路径）。
  UI 侧给 broker 的临时 settings 必须“live settings 拷贝 + activate_ai_service
  覆盖层”（`EndpointEditor._cli_settings/_provider_settings` 同构）——裸平铺
  dict 会让 group 编辑器回落默认 `grok_account`，模型发现拉错厂商列表。
- **断句长度的双轨制（2026-09-03 追加轮起）**：云端模型返回的 13-16 字完整成分
  语义优先、本地不硬切；本地回退路径 `FALLBACK_COMFORT_MAX_CHARS=12`——13-16 字的
  MOSS 原句走词感知 DP 重切（`comfort_max_chars` 罚项），保证单行不折行。
  prompt 目标：中位 8 字、常见 5-10、软上限 12。
- **词中切点"挪字修复"跨换气间隙也要做**：`repair_mid_word_adjacent_cues` 把
  挪切点（词整体归左或归右，不合并）与真合并解耦——前者允许 ≤
  `MID_WORD_MOVE_MAX_GAP_SECONDS`（2s）间隙，后者仍受 0.75s/5.05s 原门；
  说话人重叠锁定段不动。漏修症状=下一句首字挂在上一条末尾（"…抵抗面｜对对…"）。
- **normalize 的最短可读时长按字数放宽**：量化与碰撞推挤两处均取
  `max(0.35s, min(5s, 字数/12字每秒))`，防阶梯串兜底；改动需过
  `test_normalize_push_respects_reading_rate`。


## 术语库统一列表 / AI 联网更新 / 识别记录根（2026-09-18 IV）

- **术语库主列表**（main_ui_glossary）：builtin 参考 + learned 确认词条合并为单张 QTableView
  （术语/分类/来源/状态/操作）；同规范词去重、来源标签叠加（"已确认 / 内置参考"）；分类一律中文
  （`_REFERENCE_CATEGORY_LABELS` 映射 profile/lexicon 英文 key）。筛选=搜索+分类+状态；空态区分
  "没有符合筛选条件"与"还没有词库"。删除折叠内置参考区后，原 108（去重）/152（原始和）口径分裂已统一
  为去重词条数，并单独标注原始资料记录数。
- **隐藏参考词**：`learned_game_terms.json` `games[identity].hidden_reference_terms`（增量字段）。
  `subtitle_core.load_active_game_lexicon_names()/builtin_reference_terms_for_game()` 默认排除隐藏词
  （`include_hidden=True` 仅供管理界面浏览）——识别弱候选、计数、AI 更新（glossary_skill.diff 的
  excluded 守卫）都不再使用隐藏词，更新不会复活。2026-10-17 起任务快照
  （`terminology.snapshot_glossaries`）也读这个键（旧键 `hidden_references` 仍认）：被隐藏的图鉴名不进
  `reference_terms`，被隐藏的内置资料词（非用户核验来源）连同别名不再生成 `TermEntry`，不当热词、不做替换。
- **AI 联网更新 Skill**（glossary_skill.py + glossary_skill_ui.py，SKILL.md 在 .agents/skills/
  game-term-search，.agents 不入库）：能力探测（grok/antigravity CLI、bailian=服务端搜索；其余如实报
  unsupported_search）→ `structured_complete`（JSON Schema 契约 + enable_search/forced_search）→
  `search_evidence` 门槛（无实际检索证据整次中止）→ 差异分类（新增/别名补充/与确认纠错冲突/暂不能
  核实）→ 勾选预览 → `add_learned_mapping` 幂等入库 → `glossary-update-history.json` 会话可撤销。
  页面 AI 选择器对 settings 深拷贝做**仅本次**覆盖，绝不改全局配置/密钥。批量队列顺序执行、取消即停、
  逐游戏结果互不影响、仅自动应用默认安全项。
- **识别记录根**：`reporting.REPORT_ROOT` 默认 `%LOCALAPPDATA%/2ByteASR/reports`（跨 EXE 重建存活），
  安装树 reports 为只读 legacy 根；`load_recognition_records` 多根并集按 (stem, media.path,
  started_at) 去重——同任务多阶段报告是单文件=单记录，同媒体真识别两次（不同 started_at，旧报告按
  时间戳归档改名）保留两条。`repair_recognition_history` 从 dist-prev 旧包**复制**导入（原件保留）。
  注意 `REPORT_ROOT`/`LEARNED_TERMS_PATH` 是 import 时常量，测试须直接替换属性而非 setenv。

## 已知技术债（摘录，全表见 `docs/KNOWN_ISSUES.md`）

- `subtitle_core.py` 仍是兼容门面；阶段模块经它共享只读常量，目标是最终移除剩余 `import *`。
- `moss_firered_pipeline.py` 约 17 万字符的单文件，冻结历史布局，拆分需专门一轮。


### 2026-09-12 启动与HTTP故障收尾

`subtitle_core.run_startup_self_test`等兼容入口仍保留，具体自检函数由`startup_selftest.py`持有并通过兼容模块读取实时配置；`domain_terms`先定义纯函数再绑定旧入口，避免leaf-first导入循环。HTTP请求在response.close异常时也必须释放完成事件，清理异常不覆盖已经取得的有效正文；length截断保留原分类，交给已有分块逻辑处理。此变更不调整Recognition结果、工程或settings schema。
# 2026-09-20 时间轴输入与说话人证据

Studio 经 `capture_recognition_snapshot` → `RunOptions.recognition_snapshot_json` → 服务层 `prepare_recognition_input`，先生成整段成片音频，再启动任何识别分支。16k 单声道 WAV 保留空白、片段速率及音轨混合；锁定不参与静音。源文件 stat 和音频图参与任务缓存指纹。结果使用独立任务目录保存，迟到结果不覆盖当前编辑。默认管线不再生成 `_剪映文稿.srt` 或 TXT；工程保存成功是完成条件。

`speaker-evidence/` 保存实际请求参数、原始响应、归一化/合并、MOSS 原始、混合、对齐、校对、最终层。MAI 使用 OpenRouter verbose_json 和 Azure diarization；word speaker 是 phrase 标签继承。普通 Flash 丢弃声道伪标签；Filetrans 提交 diarization_enabled。独立请求身份隔离，可选 API 文本 + 完整 MOSS 时间轴；歧义词保留 S00，短换人回应不得被最终语气词清理吞掉。详见 [ADR0043](../adr/0043-timeline-recognition-snapshot.md)。

## 2026-09-23 方案记忆与术语证据

方案选择只记录 last_selected；识别 worker 成功启动后原子记录 last_started 非密钥快照，启动恢复优先使用该配置，端点保存失败不发布新的显示身份。Grok 等适配器的真实 search_receipt 进入术语任务；完整建库按角色目录优先，MediaWiki 保留游戏 API 前缀，逐页发布名称及准确请求 URL，HTTP 回执保存状态和正文哈希。目录核对与页面核对分开；覆盖不足、预算耗尽或来源阻断返回可续跑的部分状态。未核对版本、失败来源、缺失分类可在预览展开查看；无来源或冲突别名不默认采用。见 [ADR0056](../adr/0056-workflow-selection-and-source-evidence.md)。

## 2026-10-01：可选文字AI的有效任务计划

`recognition_plan.text_ai_plan` 从本次设置快照和 recognition_purpose 决定 polish/group；旧配置缺少 enable_ai_polish 时保持既有校对行为，用户可显式关闭。UI保存、识别方案非秘密快照、worker绑定、t=0预检、polish执行和group缓存使用同一决定。关闭步骤不解析provider/凭据、不建立客户端或发送请求；本地group使用grouped_local独立缓存，不能复用AI校对/断句结果。在线ASR自己的凭据检查继续保留。

2026-10-15 没填 Key 照样出字幕：开始识别时 `persist_ai_configuration(local_without_key=True)` 把“开着但这一步的 Key 从没填过”的步骤列进 `local_roles`（只看缺 Key；地址、模型等其它错误照旧报错），`MainWindow._run_settings_snapshot()` 只在这次任务的设置快照里关掉这些步骤（已保存的开关不变，填上 Key 后自动用 AI），运行日志与进度页写“没填 API Key：这次用本地规则……”。任务报告的 `switches.use_ai_grouping` 按这次计划（`text_ai_plan`）写，不再读全局开关。

2026-10-21 没填 Key 时界面上就是关着的，开始前先说：`ui.text_ai_roles_without_key` 用 `persist_ai_configuration(dry_run=True, local_without_key=True)` 逐步判断（当作开着来问，密钥框里刚填的 Key、CLI 登录、本机回环都算有 Key），`MainWindow._sync_ai_switches_with_keys`（由 `_refresh_ai_summary`、密钥框 / 地址变更、开关切换触发）对“开着但缺 Key”的步骤调 `SwitchControl.set_forced_off`：显示关闭、禁用，`isChecked()` 仍是保存的选择，所以保存、取消、识别方案快照照旧读它；开关下方 `ai_key_off_note` 写原因。开始识别时，在“本次识别会上传音频”之前，`_confirm_run_limits` 用 `_run_limit_lines` 列出这次的限制——`_text_ai_local_roles` 里缺 Key 的步骤，和 `run_disclosure()['word_timing']` 为假（字幕时间轴关闭、且云端模型不回字 / 词级时间）——弹“开始前请确认”（继续生成 / 去填 API Key / 取消；“以后不再提醒”按缺哪几步 + 有无字级时间戳记在 `run_limits_ack/<签名>`）。分析用途的识别不问；`TWOBYTEASR_TEST_ROOT` 下只写日志不弹框。

本机custom loopback服务可不带鉴权，空key时不发送Authorization；公共端点与明确云端provider仍要求凭据，HTTP仅限loopback、TLS规则保持。真实已有DeepSeek配置的生产校对已用原创短句验证一次；本地模拟/HTTP错误测试与该请求回执分开。

## 2026-10-03 语境术语与保守数字

`terminology_retrieval` 仅召回本次固定启用快照的规范词、确认别名和参考名；局部音形、两套独立ASR与只读邻句参与排名，来源/状态进入最终实际请求预算。音形本身不执行替换。`correction_safety` 只允许实际已发送、完整且非歧义的专名，保留普通中文、跨专名边界与同家族证据反例。`TermResolver` 继续本地执行确认映射和Latin大小写，0/O保持安全。每句原文→召回→发送→返回补丁→采纳/拒绝→最终保存在 `caption_arbitration.terminology_polish`；参考仍为未确认资料。

`number_fidelity` 是提示、格式化与校对后处理的共享策略：中文普通1–9源写法保留，明确≥10、小数、百分比与比例规范，约数/成语/确认术语保护，重复逐次保留。仅可追溯到本次可靠源文的AI小数字改写可恢复；开关关闭不运行，既存工程不自动改写。拼写派生字戳必须保持来源与需要声学再对齐标记。快照与缓存固定 `numeric-events-conservative-v3`、`glossary-context-recall-v3` 和 `correction-edits-v4-context`，旧批次不因同名模型被错误复用。

公开接口诊断由真实HTTP发送/字节活动/SSE/JSON字段产生；配置模型与响应模型分开，usage与最后活动时间保留。只显示明确公开返回的摘要；DeepSeek官方 `reasoning_content` 可按已返回字段展示，第三方同名接口不自动获得该能力。无该字段时说明未返回，thinking关闭时不模拟推理进度。CLI内部事件不作为公开思维链。

## 2026-10-05 GE 术语生产契约与当前词库重校对

本节覆盖上方历史召回/文字缓存版本描述，保留原任务证据。GE 原任务固定 revision51 快照合并后有 86 个有效规范词；旧请求召回的 EDG、nobody、Stew 三项是匹配结果，不是固定三项上限。快照只有 CHICHOO 规范名而无“球球”别名，也没有 autumn、Smoggy、PatMen。`terminology_retrieval.retrieve_candidates` 的 `glossary-context-recall-v7-reference-bridge` 在既有召回后调用 `terminology_support.enrich_reference_bridges`：已确认无歧义规范词可从同 cue 的完整有界 Latin token 近形证据建立桥，但将主稿与独立 ASR 中的该 ID 分别替成规范词后，完整局部语句必须一致。主稿 `stu`、FireRed `stw` 到确认项 Stew 的此类支持属于有据文字规范化，不是原音已核验。

`batch_entity_bridge` 仅沿本批 anchor 的 ±20 个 segment ID 范围传播同一有界 ID，同时要求当前 cue 完整文本仍匹配、当前位置有独立原始 ASR 局部支持。`_local_reference_tokens` 用同一语法位置的词邻居匹配，允许标点和可选“了”差异；该位置出现 PatMen 等明确竞争 ID 时否决桥接，不能被邻句一致覆盖。FireRed 的截断 `st` 只记 `partial_identifier_only`，不能当作完整实体的一票，所有桥接回执均 `acoustic_verified=false`。小型已确认选手 roster 只给 `enabled_roster_context / review_only`：至少已召回两个选手，且同启用库余下 confirmed peers 不超过 12 才补上下文，不从大目录截 first-N；这也不授权任何自动替换。原快照缺失的“球球”“奥特曼”“smo给”“panda”保持待检查/缺规范词信号，不猜 canonical，不回写用户别名库。

`correction_safety.apply_correction_edits` 必须同时检查模型实际提案、已发送规范项、confirmed/无歧义状态、当前 cue 文本与局部证据。采纳记录带 `confirmed_exact_alias`、`confirmed_id_reference_bridge`、`confirmed_id_batch_entity_bridge` 或 `ongoing_aspect_spelling` 等明确 `rule_id`；普通“再往→在往”仅在“已经/现在/目前”等持续动作语境和模型 context 提案下成立，不能许可“再往前走一步”这种重复动作改写。未确认、跨 cue scope、改动后的旧文本、叠话保护、竞争实体、数字事件变化仍拒绝并保留原文；HTTP/结构成功与实际采纳分别统计。`caption_arbitration.terminology_polish` 保存 input、retrieved/sent、returned、accepted/rejected edits、validated/final text 和规则依据；本地拒绝保留 `pending_rejected_edit_review`，不能仅因模型请求成功清掉真实来源分歧。`terminology_applied.segment_count` 是确定映射实际修改的段数，`replacement_count` 是替换数，原任务零段表示该 pass 没有改字，并非输入数或模型未运行。

当前版本为 `POLISH_PROMPT_VERSION=correction-edits-v8-reference-bridge-decisions`、`GROUP_PROMPT_VERSION=numeric-boundaries-v3-entity-cohesion`、`GROUP_CACHE_VERSION=snapshot-validated-grouped-v3-entity-cohesion`，与 v7 召回规则及冻结 glossary/provider 指纹共同参与文字缓存身份。它们只使相应校对/断句旧文字产物失效，不重跑 GPU、ASR、VAD、音频或删除历史缓存。`segmentation.lexical_forbidden_boundary_offsets` / `repair_lexical_boundary_offsets` 保护完整 Latin 名称、启用库 canonical/alias 和重复口述实体的内部边界；断句只改已证明原文跨度，重拼仍保持原文字与数字顺序。“球球”完整保留和已有确认别名实际替换是两条独立契约，前者不会凭空建立 CHICHOO 映射。本地确认词库可在无搜索通道时正常校对；`unsupported` 联网核验另记未执行，不能改写为 ASR/文字校对失败或已核验。

`studio_glossary_service.preview_glossary_correction` 从当前工程文本与 `cue_evidence_slice` 的独立局部来源建立新文字任务，冻结本次选中库和 provider，复用生产 `call_correction_api`；不调用新 ASR、不把原文当作回滚人工编辑的建议。`PreviewBinding` 拒绝工程对象/文本变化后的过期结果，选择差异经 `BatchReplaceTextCommand` 一次事务应用、undo/redo，并保留原 ASR、位置、时间与身份。字映射优先 `cue_words` 已投影至当前 cue 域的 `AlignedWord`，不能用 10000ms+ 原音频词去过滤 1000ms+ 剪辑后字幕；独立 caption 无可靠本地词时保存空 mapping 和 `segment-only-no-word-alignment / requires_acoustic_alignment`。拼写变化的 `term_local_mapping` 即使有界、文本完整仍待声学对齐；仅有可信 exact 词流的 case-only 改写保留原时间与 exact 状态，已有 derived/degraded 流不会因此升级。旧词 overhang 只裁派生外边界并保留裁边回执，不创造内部锚点；原证据不覆写。

当前 GE43 最新安全门生产服务回放 [ge43-service-r9/result.json](../../archive/source-relocation-cleanup-20261116/README.md) exit0、63 checks：旧真实提案22/37/38映射到当前cue20/35/36，三处有据修订、manual CHICHOO12保持；派生词完整、当前域/范围有界、derived pending、原ASR/词流/身份/位置/时间及confirmed词库SHA保持，undo/redo、save/reopen和SRT/ASS读回一致。此前r2空word overrides、r4外边界overhang失败及r6/r7中间服务回放保留。r8末项input SHA失败源于用户另一工程实时人工编辑的pending-learning journal增长；[concurrent-learning-audit.json](../../archive/source-relocation-cleanup-20261116/README.md) 只读核对6项、external_only=true、原evidence及accepted状态保持。该journal不参与本次confirmed词库输入，r9仅在tmp服务脚本核验保全snapshot并单列live外部变化，不回滚用户编辑、不改生产。保护口径为48项原样+1项外部人工更新，GE/confirmed learned_game_terms/日常保持。

`tests/test_ge_edg_terminology_replay.py` 16项保留真实三提案与同句/同批PatMen反证、数字破坏、歧义及实体边界回归通过，日志 [ge-term-final-r4.log](../../archive/source-relocation-cleanup-20261116/README.md)；当前/源时间域、case-only、无可靠词的测试另在 `test_terminology_studio_preview.py`、`test_cue_word_alignment.py` 和 `test_independent_caption_ripple.py`。这些是retained proposal adapter经生产服务/安全门的重放及Qt offscreen核心事务，`successful_cues=43` 表示重放checked IDs覆盖，不能当作43次新回答、新GPU/听音或联网成功。正常源码术语窗口30门已通过；r9保全结果为最近已过服务记录，QC置信度窄修后的service-r10/gui输入6及最终独立r7候选验证待验，不把GUI事务重放当成重复声学/安全裁决。

## 2026-10-04 云端 Filetrans 与退役说话人能力边界

新云端录音文件入口只使用 Qwen Audio 3.1 ASR Filetrans，模型 ID 为 qwen-audio-3.1-asr-flash-filetrans；本地 Qwen3-ASR 仍是独立复核能力。旧云端 Qwen 配置按幂等迁移升级模型和协议，同时保留合法 workspace URL、凭据引用、OSS 配置及已选主转写角色。独立 Nemotron 的新任务、工坊页签、注册、worker、环境和安装入口已退役；旧工程里的 speaker_id/标签及 MOSS、云端 ASR 原生说话人证据继续可读。MAI 最新入口要求实际渠道暴露的新模型 ID：本机 OpenRouter discovery 尚只暴露旧 microsoft/mai-transcribe-2，不伪造 2.1 ID、不继承旧分数、不把空模型加旧 key 显示成已配置。

最后范围核对也移除了 `qwen_api` 工坊卡和默认 `dashscope` 同步短音频预设。[官方 Qwen-ASR API](https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference)确认 `qwen3-asr-flash` 使用同步短音频协议；官方页面没有证实它就是旧 Qwen Audio 3.0 的别名，也没有给出可据此保留该入口的独立底层模型保证。本轮按用户“云端 Qwen 只留 Filetrans”的范围执行，不能将历史参考分中的同代命名推测当作事实。除已识别的旧 Qwen Audio 配置外，只对 `provider=dashscope` 加准确旧默认 `model=qwen3-asr-flash` 做自动迁移；未知自定义部署和其他 provider/model 保留，保存的 URL 与协议不静默改写，已退役的云端短音频型号在实际请求前明确拒绝。本地 Qwen3-ASR 和 FA 配置不参与迁移。同一 host 的原有 provider 密钥仍从既有 scope 读取，不复制或改写秘密。旧方案 ASR 书签先使用同一迁移再回填控件，遗漏 URL 时保留当前工作台；密钥占位提示只使用 ASR 服务凭据读取器，不能借用任意 AI stage 密钥。最终60条协议、取消、迁移、旧方案回填、凭据边界及三语退役提示回归通过；私有 desktop 的中文38、英文42、日文42真实控件门及退出0通过，包含 Qwen 3.1 卡片、详情和顶部当前服务名称的三语显示。证据在 `tmp/real-use-20261004/qwen-cloud-retirement-tests-r2/result.json`、`qwen-cloud-retirement-languages-r3/result.json` 与 `qwen-cloud-retirement-final/result.json`。

父进程固定本次设置、API key 和 OSS 凭据，通过 worker stdin 传递；密钥不进入 argv、磁盘回执或日志。Filetrans 提交 channel_id=[0]、本次 diarization_enabled，以及本次启用术语快照的 canonical_terms；不发送别名。即时 vocabulary 保留大小写和 0/O 等字面，context 按完整词预算最多 400 字符。不合热词规则的词（非 ASCII 超过 15 字、纯 ASCII 超过 7 个空格分词、含换行）和排在第 2000 个之后的词跳过，不进 vocabulary 也不进 context，列在 `filetrans_vocabulary_dropped`（词 + 原因，最多 200 条）与 `hint_counts.vocabulary_dropped`（总数），并写入任务目录的 `submission-parameters.json`；以前整批 `input_limit` 报错（2026-10-17 改，同 MOSS keyterms）。跳过列表不进缓存身份：它不改变送出的内容。若使用 vocabulary_id，先在实际 workspace 查询编译状态、绑定模型及词数，目标模型必须匹配 3.1，总词数含即时词不得超过接口限制。

完整媒体在上传前验证解码、单声道 16k 音频及服务大小/时长约束。任务身份包含音频、模型、固定提示和账户指纹。SUBMITTING 未知结果不重复提交；task_id 一经返回立即持久化，恢复查询沿用原任务，不再次上传/提交。全部子任务成功且结果已下载、原生时间戳校验及本地解析持久化后才能清理上传对象。远端确认 CANCELED、仅本地请求停止、失败终态分别记录。新 Filetrans 行标记 native_timing_owner 与 qwen31_native_word/sentence；中文名称文字修改的派生字戳不冒充新声学对齐。

本轮同素材全新生产请求 task_id=36506f56-a3d5-43dd-a4de-dbe5d1dac482 成功得到 14 行、4 个 request-local API 标签，0.08–56.19 秒；上传/提交/轮询事件和参数已保存，无隐藏缓存复用。真实输出仍有柏林、SOP、折等错误，不能宣称自动姓名修复。全量新结果仅作独立诊断；历史 35 句修订工程只用有旧 accepted_spans 证据的撤销和明确的本工程人名确认。新增尾句“所谓的走”采用 55.730–56.190 秒原生时间，FireRed/Qwen3 局部独立输出均支持字面；API_S02 身份不映射为历史 NEMO 标签。局部复核并未验证混合音频中的说话人身份或补齐叠话。证据：tmp/real-use-20261004/cloud-source-request-r1 与 local-acoustic-recheck-r1。


本轮原生身份最终验证：正常source/最终frozen/实际root各28项，三语言custom名称与实际三角色/队列同源；真实MOSS新短对话与洛克2/1身份贯穿生产合块、断句、save-load和分轨输出。旧单人缓存不生成第二身份。最终本地daily SourceSHA deb63de…5614d3，详细证据见[本轮交付](../../releases/local-studio-workflow-20261004/README.zh-CN.md)。

## 2026-10-06 已提交词库、同源场景与分位置校对

本节记录本轮最终 r4 的生产契约与验收范围，更新上述历史提示/缓存版本和本轮较早阶段结论。`content_scene` 在本地统一解析显式用户场景、唯一启用库领域元数据、混合/未知来源；现有 `profile_json` 冻结库领域及 revision，支持上下文的 Qwen、召回、生产校对、断句与 Studio 当前词库任务共用该对象。文件名只供只读语境，不补写比赛常识。`TermLibraryDialog.prepare_for_task` 在新 RunOptions 前提供未提交草稿保存/放弃/返回；草稿固定稳定词库归属、显式读取当前控件值，保存失败不得冻结，重试旧任务仍用旧快照。“试一下”分别显示浏览预览和真实本批结果、库版本与具体缺项/关联/启用/歧义/语境过滤原因；关联别名须可见预览确认，不能在启动时注入两条目标。

`content-scene-v2-clause-topic` 将已确认无歧义昵称归本地名称规范化，普通影视/童年语境按同一句分句过滤；“看选手打比赛”与“电影里的比赛”分别判断。canonical 保留用户拼写。多路位置检索缓存发音索引，候选、实体角色及原文跨度进入版本化生产校对请求；distinct ASR 文本去重但保留独立家族，公共定义及规则只传一次，完整调试证据仍在本地。疑似词回执的候选、当前位置、非空依据及真实接受修改必须一致，否则保存原模型提案并记录待审，无额外远程裁决轮次。保护器从实际来源计算独立支持，不信任 basis 标签；MOSS-dialogue 取真正 FireRed 参考，`panda→padman` 只有一份精确支持、缺规范词仍拒绝。已规范成 CHIOCHOO 的名称不能因 CHICHOO 的两路票被改回。

上层 grouped 缓存固定 v5 共享场景/完整短素材策略，实际提示为 `protected-boundaries-v3-context-compact`。短素材不按每10条机械拆批，完整ID和强制说话人/词边界及实际编码预算仍受校验；调度收敛到本地 broker/资源治理容量，账号容量未探明。`unified_glm_processing` 表示共用服务配置，不代表合并请求。Qwen零分占位记 TEXT_CONFIDENCE_UNKNOWN，实际复核范围为 VAD 人声短窗，并未为提速减少所选复核功能。详见 [ADR0090](../adr/0090-committed-glossary-scene-and-position-adjudication.md)；规划长度、源码回归与实际远端请求分别记录。

授权后的公平对照属于修订前 v12：相同 UI 保存的 revision57 快照和保留的50条处理记录，旧6请求189.111s／新2请求164.851s，总时长减少12.83%，两分支50/50校对无回退、AI断句原文/边界通过。仅执行一对；新校对101.337s反而慢于旧61.661s，AI采纳均为0，不能据此推导准确率提升、稳定提速或当前v13性能。完整数据见 [v12 同条件对照分析](../../archive/source-relocation-cleanup-20261116/README.md)。

旧正常Home任务 `be35a8be16774f9ab449ac7cfb955b36` 的失败状态保持：三本地模型完成，50条处理记录形成57条保存字幕；首次Grok取得成功终态，checked_ids与50输入ID一致，但完整body不可恢复、后续编辑保护未执行。可选新增疑似词“叶林”给出越界跨度 `[7,9)`，旧接收器错误地整批repair，第二次剩余17.671s超时，校对50条回退；断句请求被本轮两次硬预算挡在提交前，使用本地回退。这不构成完整云端成功。见 [旧Home失败根因](../../archive/source-relocation-cleanup-20261116/README.md)。

当前协议为 `correction-edits-v13-optional-suspect-local-quarantine`。optional `new_suspects` 通过传输schema后在本地逐行验证，坏类型/跨度/未知ID保留 `raw_model_row`、`validation_errors`；可归属cue进入该cue待审，无法归属进入全局review/summary、cache及Studio/重试receipt，并保留实际批次与输入来源。它们不能授权正文编辑或触发整批repair；mandatory checked_ids/cues/edits继续严格。缓存/协议签名随版本更新。真实 `[7,9)` 坏跨度、`[6,8)` 正确跨度、未知ID/坏类型和mandatory坏结构的隔离回归证明局部保全；后述成功云端没有返回坏optional，不能把这次响应当作坏元数据处理的线上验证。正常Home再Start仍会执行FireRed/Qwen，Studio文本预览明确不重跑ASR。

最终 r4 完整包（SourceSHA `36a1a6d72f3b0f96dd2bba94aa0b1230fc2763de0bce82efc44a3882c04138b1`）经正常Studio当前词库文字复核，使用同素材的57条当前字幕、50条原ASR证据及revision57词库。实际Grok4.7仅1次提交/CLI请求，无repair，87.444s取得完整assistant、成功terminal和完成清理；mandatory按输入顺序覆盖57条，57成功/0回退。9个输入疑似位置均有回执，9条字幕仍待审；两项stu→Stew因本地独立精确支持不足被拒绝，AI采纳0。新发现“御城”在cue50的 `[2,4)`与当前原文一致，原row保留且标为pending；坐标合法不代表专名或原音核验通过。实际prompt版本/场景/词库来源与完整响应、阶段校验和SHA见 [r4分阶段签收](../../archive/source-relocation-cleanup-20261116/README.md)。本次追加最多2次授权已耗尽：第一次总时限超时并回退57条，第二次文字复核成功；此前r3审计守卫误判为零发送，不能计作模型请求。未新增ASR、断句或联网核验，也未宣称全部质量通过。

这次真实预览产生0建议，未Apply或注入可保存差异；普通Save保持57条正文、时间、说话人、原文、证据引用及原recognition reference，已有4处CHIOCHOO/2处autumn属于先前本地确认规范化，不是新AI修改。其完整审计随后因点击不可见的导出目录按钮失败，原 `passed=false` 回执保留。独立 r4 离线正常入口完成同一保留工程的四格式57cue导出、13s压制与117项检查，provider0、无新推理，见 [r4交付验收](../../archive/source-relocation-cleanup-20261116/README.md)；该旧冷Home工程与本次Save副本的57条字幕及原ASR证据逐项相同，见 [语义连续性](../../archive/source-relocation-cleanup-20261116/README.md)。文字复核、保存连续性和离线交付各有证据，不能合写成原审计全程通过或原Home云端失败已被改写。

## 2026-10-23 首页 AI 卡与 AI 文字服务设置（方案 B + 设置窗口 D2；分支 `claude/home-ai-card-20261022`，源码，未打包）

白话：首页「AI 智能断句」从一行小字变成识别方案下面的一张卡；没连上 AI 时它和「内容与术语」整块蓝灰、内容盖毛玻璃。AI 设置窗口改成左边引导、右边表单，按“拿 Key → 贴上 → 测试”一步步走，测通后左边是成功卡片。设计画布与用户的选择见 [计划](../exec-plans/completed/2026-10-22-home-ai-card-redesign.md)。

- **首页卡**（`app/home_ai_widgets.py`）：`HomeAiCard` 取代原来的 `SettingTile` 一行（仍提供 `clicked` / `set_summary` / `apply_density`，`setting_tiles['ai']` 照旧）；状态来自 `ai_connection_record.feature_gate`（ready / off / no_key / untested / failed，测试进行中另算 testing），`MainWindow._refresh_home_ai_chips` 组成 `AiCardView` 后 `set_view`。短窗口（高度档 0）用紧凑形：不显示「AI 文字处理」一行和功能标签。
- **锁定色与锁定面板**：`design/home_qss.py` 的 `ai_lock_palette(theme)` 用固定钢蓝 `#7c9cbd` 与主题表面色混合（不加主题字段）；`[aiLock="true"]` 的 AI 卡与 `homeContentProfile` 变灰。`FrostOverlay` 盖在「内容与术语」的内容区（标题行和「管理术语库」不盖），是用户 10-23 定的设计 G：底图是内容区截图（先铺在色带颜色上，否则透明处变黑）→ 去色 → 缩小约 9 倍再放大，上面画蓝灰横向渐变（0.84–0.90 不透明，字看不出来）和圆角边；左边 `LockTile`（主题色实心方块 + 白锁 + 光环）、标题（`set_gate`：没连上「连上 AI 才能用」/ AI 关闭「打开 AI 才能用」）、一句说明、主按钮；右边三张 `homeFrostTile`（图标、名称、小锁、七个字以内的用途）。点哪里都发 `activated` → 打开 AI 设置。窄的时候先藏说明、再藏用途。不用 `QGraphicsBlurEffect`。
- **字幕显示锁住**（`MainWindow._sync_translation_lock`）：没就绪时下拉框 `setEnabled(False)` 停在「只显示原文」，`aiLock` 属性给蓝灰虚线样式，「只显示原文」项带锁图标（普通与禁用两种模式同一张图，不被系统变灰），标题改成「字幕显示 · 连上 AI 才能翻译」；保存的 `subtitle_language.output` 不动，就绪后恢复。另外两项仍是禁用状态并写“（需要 API Key）”。
- **AI 设置窗口**（`MainWindow._open_ai_settings_dialog`，借用 `ai_panel`）：左栏 `app/ai_settings_widgets.py::AiGuidePanel`（三步或成功卡片），右栏是主编辑器（`_place_ai_editors` 决定哪个 `EndpointEditor` 在上：统一时是 `group_editor`），「取消」「保存设置」在右栏底部；`EndpointEditor` 的「申请教程」借给左栏（`host_guide`），模型 / 地址 / 协议借给「更多选项」（`host_advanced`），所以新手教学和测试仍指向同一个控件。`_refresh_ai_dialog_state` 决定状态牌照、哪个按钮是粉色（`set_emphasis`）、左栏内容。
- **尺寸约定**：服务框、Key 框、测试连接、取消、保存设置同高（编辑器样式表与 `aiDialogAction` 规则里写高度；测试按钮设 `flexibleWidth`，不让语言处理再加宽）。`AiGuidePanel` 按所有状态里最高的那个报高度，「API Key 是什么？」连上后隐藏但保留位置，所以没 Key / 贴好 Key / 已连接三种状态窗口一样大、按钮不动；窗口高度在打开后、缩放与样式套用完再量一次，状态变了也重量。

<!-- ai-dialog-width-20261025:start -->
## 2026-10-25 AI 文字服务设置的宽度（分支 `claude/ai-dialog-width-20261025`，21:51 换入日常）

白话：表单放在没有横向滚动条的滚动区里，窗口宽度又是写死的数，所以表单比窗口宽时右边直接被切掉（用户 0.8.5 截图：「更多选项」打开后服务框、Key 框、「保存设置」、协议框、「断句提示词」都看不全）。现在窗口至少和表单一样宽，表单本身也少要宽度。计划与检查见 [计划](../exec-plans/completed/2026-10-25-ai-dialog-width.md)。

- **窗口宽度**（`_open_ai_settings_dialog` 里的 `fit()`）：不小于 `body.minimumSizeHint()`（加竖滚动条宽）；主窗口放得下时再加宽到「让 AI 负责」那一行（`_ai_options_row`）拿到它的 `sizeHint`，即说明能一行。「更多选项」还没打开时按「更多选项」那一行（`_ai_advanced_head`）减去框的边距估算，打开时不跳；关着的框先把里面各层布局 `invalidate()`，否则换语言后还用旧文字量。超出主窗口（`window_constraints.available_rect(within_parent=True)`）时开横向滚动条。只加宽不缩窄；加宽后再排一次 `fit()`，因为变高后出现的竖滚动条会吃掉一点宽度。
- **表单少要宽度**：开关旁的说明、「断句另用一个服务」旁的说明和「更多选项」关着时的那一行是 `ai_settings_widgets.NoteLabel`（`sizeHint` 是一行的宽度，最小宽度是最长的词，放不下就折行）；`EndpointEditor` 的「协议」在网格里单独一行（以前在模型行末尾）；成功卡片的测试时间和「AI 现在能帮你做这 4 件事」可折行（左栏固定宽）；没填 Key 的提示横向 `Ignored`，不撑宽。
- **「让 AI 负责」与右边的模型组**：两边都不加伸缩系数、都是 `Expanding`——Qt 对有伸缩系数的项只按最小宽度分配（`QLayoutStruct::smartSizeHint`），以前 2:3 的伸缩让说明拿不到一行；右边放在 `YieldingBox` 里（`sizeHint` = 最小宽度），行不够宽时先由右边让出，有余再两边平分。
- **开关不被挤**：`SwitchControl` 没有最小宽度，这个面板里的开关用 `keep_label_width`（横向 `Minimum`）。没改 `SwitchControl` 本身（全应用都在用）。
- **检查**：`scripts/verify_ai_dialog_width_headed.py`（场景 `ai-dialog-width`）在每种状态下把每个可见控件的右边映射到可见区，比较宽度、开关与按钮是否被挤；`--languages`、`--zoom`、`--state no_key`。
<!-- ai-dialog-width-20261025:end -->

## 2026-10-17 主页版面 C′（右边设置收成一张卡；14:52 已进日常 `daily-20261017-home-c`，深色调淡 16:03 进日常 `daily-20261017-home-c-dark`）

白话：标题行是「本批字幕」和识别方案的下拉框（自然宽度，不再撑满）；空态拖放区一行；左边字幕工作台卡片；右边一张卡片从上到下是三张模型卡（三栏顶边、细线分隔、各自身份色）、AI 智能断句一行、内容与术语（三栏）和字幕语言与输出一行。计划与设计画布见 [计划](../exec-plans/completed/2026-10-17-home-layout-c.md)。

- **版面**（`app/ui.py` 的 `_settings_page`）：`home_settings_card`（`QFrame#homeSettingsCard`）依次放 `homePlanBlock`（只有 `recognition_plan`，无边距）、`home_process_card`（AI 段，`SettingTile` 一行：标题与服务、三个状态标签、`ai_key_help_button`、设置 AI）、`content_profile_card`（内容段：游戏名称与最近 | `batch_glossary_card`（术语库校对）| `term_search_panel`（联网补充核验），下面细线和 `_build_subtitle_language_row` 的一行）。2026-10-22 起 AI 没连好时锁住要 AI 的功能（用户：没填 API Key、没测试连接就不能用）：`providers/ai_connection_record.feature_gate` 看字幕校对服务有没有 Key、「测试连接」有没有通过（结果按传输方式、服务、地址、模型和 Key 的 SHA-256 记在 `%LOCALAPPDATA%\2ByteASR\ai_connection_checks.json`，不存 Key，重开仍算，换 Key 或模型即失效）；不是 `ready` 时 `MainWindow._apply_ai_feature_gate` 把「术语库校对」「联网补充核验」变灰并写原因（「去设置 AI」可点），「字幕显示」的两项翻译变灰、只显示原文，任务也按此执行；保存的选择不被改写，连上后原样恢复。标点是本机规则，不锁。AI 卡在未测试或失败时多一个「测试连接」。识别方案工具栏 `plan_header_layout` / `plan_controls` 回到 `page_heading`；控件名都没变。
- **模型卡**（`app/ui_recognition.py`）：图标在角色名与模型名左边；「点击更换 · 详情 ›」与状态标签同一行（有恢复按钮时「点击更换」让位，卡片仍可点）。（2026-10-18 起改为版面 A，见下一节。）主页按窗口高度档位给固定高度 `home_plan_height(tier)`（152 / 170 / 200），四档 profile 门槛与最小高度相应下调；名字槽按实际需要的行数（三张取最高）。
- **高窗口多出来的高度**（`MainWindow._fit_home_rhythm`，窗口改尺寸后 60 ms 跑一次；载入素材不重算——按拖放区空态的高度算，载入后只是拖放区变矮，卡片不会过一会儿再跳一下，新手导览第 ② 步紧接着指向语言那一行）：按页面自然高度算剩余，先给拖放区与模型卡各最多 40 px、各段内边距最多 10 px，还剩的一半放在拖放区与卡片之间（最多 40 px）。不拉伸卡片、不让模型卡与封面等高（用户 10-17 否决了“与封面齐高”）。
- **样式**（`design/home_qss.py`）：设置卡底色 = 主题 surface；模型卡用 `theme.role_colors` 的底（浅色 0.15；深色 0.05，10-17 晚上用户说深色下“有點醜和搶目光”后调淡），首尾卡圆角跟卡片；AI 段与内容段整段用区域色（`zone_colors`，浅色 0.10 / 0.09，深色 0.045 / 0.04），段与段之间一条区域色细线；工作台卡片深色也调淡（0.045）。模型卡图标：浅色主题是实心身份色方块配深色图形，深色主题是淡色方块配身份色图形（`theme_manager` 的角色规则与 `RecognitionRoleCard._icon_color`）。葡萄夜幕的字幕时间轴身份色由橙 `#d6957c` 改为暮蓝 `#8fa6d8`（`ui_theme` 的 grape `role_colors`，用户说橙色在深色下特别抢眼；完成对话框也用这组颜色）。模型卡字号在 `design/main_ui_theme.py`（12–14 / 18–26 px，10-18 起模型名 20–28 px），状态标签各档都是 12 px（旧的大卡 15/16 px 规则已删）。

## 2026-10-18 首页模型卡版面 A 与模型语言徽章（源码，未打包）

白话：首页三张卡名字下面那行以前是写死的角色说明（主力转写永远写“中文多人转写与说话人区分”，但 MOSS 官方是 50+ 种语言）；现在这行跟着所选模型走，写“语言 · 在这个角色做什么”。卡片顶行是角色名和本地/在线、状态；名字旁边是模型自己的标志；卡底是六格语言。三个选择模型窗口和模型工坊的每张模型卡都有同样六格语言（同一位置、同一顺序），云端卡补了图标。设计小样与用户选择见 [计划](../exec-plans/completed/2026-10-18-home-model-cards.md)。

- **语言数据**（`local_models/model_languages.py`，纯数据）：每个模型对中文、粤语、方言、英语、日语、韩语各一档——`strong` 主要支持、`usable` 可用但效果一般、`no` 不支持、没写的是“官方没写”；`more` 是六格以外还有多少种（只公布下限时写 `"50+"`），`summary` 是首页那行和“更多”提示用的短句（经 locales 翻译），`source` 是核对过的官方页面（2026-10-18）。只用官方 README、模型卡、论文与 API 文档。服务商未确认模型 ID 的 MAI 与用户自定义 API 全部“官方没写”。Apple 版 Qwen3-ASR / 对齐与 CUDA 版共用一条。完整逐语种清单仍在 `model_evaluation_metadata`（技术详情页）。
- **徽章控件**（`local_models/model_language_badges.py`）：`LanguageBadgeRow` 六个 `QLabel#languageBadge`（`tier` 属性：实心 / 虚线框 / 删除线 / 点线框）加“更多”徽章；`short=True` 是首页的一字标签（按界面语言取：中粤方英日韩、ZH YUE…、중광…），每格提示“语言：档位”。样式由 `language_badge_qss(theme)` 生成、控件自己套用，换主题经 `refresh_theme_palette` 重套；删除线用字体 `strikeOut`（QSS 的 `text-decoration` 画不到 QLabel 文字）。`LanguageLegend` 是选择窗口顶部的四种样式说明。
- **模型卡**（`model_workshop.ModelCard`）：任务徽章不再塞语言摘要，改为一行“语言”徽章；`sync_configure_button(state)`：未配置的在线卡主按钮已是「配置」时不再显示第二个「配置」。Qwen Cloud、阿里云百炼用 Qwen 标志，MOSS 云端用 OpenMOSS 标志，Spark-ASR 用 `mdi6.creation`（星火）配 `#1f6fe5`（仓库没有讯飞标志文件）。
- **首页卡**（`app/ui_recognition.RecognitionRoleCard`）：顶行 `role_label` + `kind_badge` / `status_badge` / 恢复按钮 `recovery`（「安装模型」「配置 API」，有它时本地/在线让位）。顶行放不下时依次：先收起本地/在线（文字进状态标签提示），有恢复按钮时再收起状态（文字进按钮提示），最后才把标签换到角色名下；顶行最少一个按钮高，有按钮与没按钮的卡名字同高（紧凑档不留）。`icon_label` 选了模型时画 `model_tile_pixmap`（白底圆角方块里的标志，或模型底色上的图形），没选或关闭时仍是角色色方块；`change_hint` 是名字右边的「›」（原「点击更换」「详情 ›」合并，整卡仍可点，提示“点击更换模型”）；`description_label` 显示 `set_note` 的原因 > 模型那一行 > 角色说明（主力转写的角色说明改成“把语音转成文字，作为字幕初稿”），紧凑档单行加省略号（`_LineLabel`）；卡底 `language_row`，没选模型时隐藏但保留位置。`RecognitionPlanWidget._sync_identity_height` 让三张卡的名字槽、说明槽同高，名字要第三行时（如日文界面的“Qwen3 アライナー + 日本語 CTC”在窄窗口）`_fit_names` 把三张卡的名字一起缩小，最多到 0.6 倍。`MainWindow._refresh_asr_summary` 在 `set_state` 后用 `model_for_backend(role, backend, provider)` 找模型、`model_role_line(model, role)` 组那一行（日语 CTC 生效时加“日语句首再校正”），再 `set_model`；名称映射（`language_timeline`）与改道说明不变。

## 2026-11-08 术语卡片搜索与布局收敛

正常入口为 MainWindow._manage_terms → TermLibraryPage._ensure_library → TermLibraryDialog。当前修订源码在 tmp/glossary-stability-20261108/source，源码与日常交付身份见本轮计划。词条搜索只连接一次 textChanged，沿 apply_filter → refresh_learned → _apply_term_filter 同步筛选。源数据快照与筛选键复用分组和结果，词条变化会失效缓存，结果应用期间收到的新输入会补用。模型跳过同值更新，同身份行的内容变化使用 dataChanged。

TermCardView 保留最多六列与自动滚动条。网格和侧栏预算统一从内容矩形、viewport margins、原生滚动条宽度取得，滚动条隐藏时仍保留同一栏空间。request_layout 与工具栏各有一个单次定时器，几何未变跳过 setGridSize/doItemsLayout。TWOBYTEASR_GLOSSARY_DIAGNOSTICS=1 可启用搜索、结果、布局及触发来源计数，search_diagnostics 返回查询、结果数、实际列数和滚动几何，默认关闭且不逐帧写日志。

## 2026-10-17 术语库页面改版（方案 A：分页；同日按你的意见做了 v2）

白话：页首两个大分页「我的词库」「线上词库」；每个词库页只留一排主要操作，词条表占满剩下的高度。计划与四个方案见 [计划](../exec-plans/completed/2026-10-17-glossary-page-redesign.md)。

- **页面**（`glossary/main_ui_glossary.py` 的 `TermLibraryDialog._build`）：`page_stack` 两页——`mine_page`（侧栏 + 词库内容）与 `hub_page`（第一次打开时放进 `glossary_hub_ui.HubPanel`）。`show_page("mine"|"hub")` 切换；`open_glossary_hub()` 就是切到线上词库分页。分页旁的数量来自 `glossary_hub.cached_catalog`（不联网）；打开页面时目录过期才在后台取一次。
- **控件名不变**：测试与验收脚本按名字点的控件都保留（`game_input`、`add_game_button`、`ai_full_button`、`ai_service_combo`、`use_game`、`batch_toggle`、`delete_game_button`、`ai_note_button`、`remove_terms`……），只换位置：AI 五个动作与服务/模型选择在 `ai_popup`，改名/给 AI 的说明/导出/删除在 `more_popup`（`glossary/glossary_page_parts.py` 的 `ActionPopup`：放真按钮的小弹出层，不是 QMenu）；新建词库是侧栏「新建」展开的 `new_library_panel`；确认/隐藏/删除所选在选中词条才出现的 `selection_bar`；`use_game` 与 `batch_toggle` 是同一个 `SwitchControl`（开 = `use_selected_game`，关 = 从本批移除）。`hub_button`、`submit_terms` 是新分页与分享按钮的旧名。
- **空词库**：`listing_empty` 里的 `start_cards`：「从线上词库下载」（切分页）与「自己整理」（新建、导入、智能建词）。
- **分享提示**：已确认 ≥ `glossary_hub.SHARE_PROMPT_MIN_ROWS`（50）条、不是从线上装的库、已知目录里没有同一游戏的词库时提示一次；「以后再说」或投稿成功后记进 `glossary-hub/prompts.json`（`share_prompt_done` / `mark_share_prompt_done`），不进设置文件。目录未知（从没取到过）时不提示。
- **样式（v2）**：`design/glossary_page_qss.py` 的 `build_glossary_page_qss(theme)`，由 `theme_manager.apply_theme` 接在窗口样式表后面，因此也覆盖 `APP_QSS` 里旧的术语库规则。只用主题自己的强调色；分页是 `glossary_page_parts.PageTab`（自绘的下划线分页，名字旁边是数量，`setCount` / `setNote` 可用 `bind_text(..., property="count")` 翻译）；词库列表是平的（选中项左侧一条强调色）；内容区一张卡片，用细线分出标题、加词输入栏、工具行、表格、本批开关；表格的分类是纯文字，状态是小圆点加文字（`glossary_page_parts.StatusDotDelegate`）。第一版的独立蓝色和多层方框在 v2 去掉（用户觉得“不和谐、重心不稳、没有视觉重点”）。

## 2026-10-17 线上词库（决定 0127）

白话：线上词库只是“别人整理好的个人词库”。装进来以后，识别、校对、替换完全照个人词库的老规则走；线上这一层只负责找到、核对、装进、更新和投稿。

- **来源与核对**（`twobyteasr/glossary/glossary_hub.py`）：`fetch_catalog` 同时问 GitCode（`api.gitcode.com/api/v5/repos/Notbad314/2ByteASR-glossaries/raw/<路径>?ref=main`）与 GitHub（`raw.githubusercontent.com`，不通时依次 `ghfast.top`、`ghproxy.net`、`gh-proxy.org`，见 `GITHUB_PROXIES`；gh-proxy.org 是 2026-10-17 加的，下一版生效），`index.json.sig` 用 `update_manifest.verify_manifest_signature(trusted_keys=TRUSTED_HUB_KEYS)` 验证，先到的有效目录在 3 秒内可被 `serial` 更大的另一个来源取代；目录缓存在 `%LOCALAPPDATA%\2ByteASR\glossary-hub\`，一天最多联网一次，离线用缓存并标明。`fetch_library` 逐个来源下载，SHA-256 与目录一致才解析；`parse_library` 只留 from/to/分类/备注/`verified_audio`。
- **安装与更新**：`plan_install` 选目标（已订阅的库 → 同名游戏的唯一个人库 → 新建），逐行给状态：`same`（你的库已有同键行）、`conflict`（和你的别名冲突或检查挡下）、`declined`（以前没勾或删掉）、`installed`、`new`；有 `glossary_lint` 提醒的改字规则默认不勾。`apply_install` 一次原子写入，行的 `provenance` 由安装程序设为 `user_confirmed`，词库条目写 `hub` 记录（`installed` 键→分类、`declined`、`created`）。用户改过的线上行（分类或写法与 `installed` 不同）在下次更新/移除时去掉标记、归用户所有；`installed` 有而现在没有的行算用户删过。
- **共享检查**（`glossary_lint.py`）：挡下空词、控制字符、超过 40 字、含汉字超过 15 字（百炼录音文件识别会整批失败）、同一来源指向两个结果、来源是另一条的正式写法；提醒两字以内中文来源、3 字以内英文来源、jieba 词频 ≥5 的普通词、扩写（来源在结果里）、截断（结果在来源里）。
- **投稿**：`build_submission` 只取已确认行，去掉理由、来源、任务编号、日期；`excluded`（行键）是用户在投稿窗里勾掉的行，也不发。投稿窗（`glossary_hub_ui.SubmitSheet`，2026-10-18 起三步）：① 选词库，列出 `submittable_libraries` 给的全部个人库（按左侧列表顺序，没有已确认词的不能选，从线上装的标“线上安装”），默认选当前打开的库；② 检查内容，逐行列出将上传的词（可勾掉），`group_findings` 把同一类检查结果合成一句：所有“必须处理”合成一张卡（这些行默认不勾），所有“提醒”合成一张卡，每类一行带「只看这几条」「都不上传」；是否还能继续只看勾着的行重新检查（两条冲突的规则去掉一条，另一条就能上传）；③ 署名、说明、勾选 CC0，存到下载文件夹、复制标题与说明，打开 GitHub 预填的新 Issue 或 GitCode 的 Issue 列表，或只导出文件。线上词库页的两个投稿按钮从第 ① 步开始；词库标题旁「分享到线上词库」和分享提示直接到第 ② 步。注意维护者 `add` 用投稿文件整个替换线上同编号词库，所以勾掉的词不在新版本里。
- **维护者**（`scripts/glossary_hub.py`）：`keygen`（DPAPI，仓库外）、`init-repo`（模板在 `scripts/glossary_hub_templates/`，并复制 `glossary_lint.py`、`glossary_hub_repo.py` 到线上仓库的 `tools/` 供 CI 用）、`seed`、`add`、`check`、`build`、`sign`、`publish --yes`。`glossary_hub_repo.normalize_library` 只在内容变化时加版本号，并把旧的英文分类键换成中文。


## 2026-10-30：转写接受状态与异常范围替代识别

本轮真实AdvancedColor首片恢复已随c91ecebf日常交付，产品固定源baa6e426。MOSI远端SUCCESS与应用是否采用主稿分开：`transcript_acceptance.gate_primary`在强制对齐/文字处理之前隔离大段稳定的语言冲突；保留原响应和正常分片，保存明确待处理范围。正常任务不新增第二遍识别或逐条检测。所选语言、请求实际参数、文本判断与自动声学样本分别记录，强制English标签不能算自动检测。

`local_language_recovery.recognize_range`复用已安装Qwen3-ASR与原worker，按整数样本连续窗口、有界批次/输出、一次模型加载执行，可取消并显式续用已完成检查点；不自动下载或另传云端。已接受结果有独立尝试身份和正文摘要，存入任务/工程及所属缓存选择；旧MOSS原响应保留作证据，不能优先覆盖当前接受结果。范围恢复还核对素材/音频图身份。音频/VAD与无语言参数的MOSS原缓存仍可复用，失效仅针对变化范围的派生正文。

实际首片50窗口/3591词与5个独立自动语言样本、生产对齐/397条英语、715条范围外保持已验证。另获授权后397条新中文实际10次/18.2秒全部完成。源码实窗入口19项、合流重开/实际mpv/SRT14项、初轮0f冻结187项及最终原启动器98项通过；模拟故障与真实音频证据分列。详细边界见[当前计划](../exec-plans/completed/2026-10-30-local-language-recovery.md)及[接受结果约定](../adr/2026-10-30-local-transcript-acceptance-and-range-recovery.md)。

最终源语言重放守门：每范围requested_language优先，兼容旧任务identity/工程字段及语言别名。工程重开和缓存命中均拒用其他源语言的接受选择，失效选择归档且保留正常范围；真实工程/PCM离线en397/it0/auto0，无新增ASR/网络，相关60项通过。c91最终实包双语16项与原入口98项通过；0f的187项为初轮完整生成证据，生成/对齐/UI代码编译一致，不冒充最终重新跑全片。

## 2026-10-31：证据投影和弱证据审核日常


完整字幕receipt只在源字符范围有唯一映射、末字确实落入冻结源区间时复用该范围，避免用FireRed恢复的区间再经API均分显示时钟二次裁字；真实修剪仍用原字时钟，不补邻句全文。数字投影消费已记录、精确位置且数值等价的number_events，保留原始观察。来源计票由真实生产字段确定，API角色不再把FireRed alternate标成通义；重复窗口、强制对齐和LLM派生文字不增加独立来源。

缺少额外证明只保留为info/诊断，current_issues和任务current_review共用弱原因清单，原始人工忽略/确认/改字不被伪造或覆盖。具体文字分歧、非法时间和可操作异常单独保留。任务事项数和工作台去重字幕数分别统计。诊断按事件区分成功校对后的保护拒绝、可选元数据无效、单批断句本地回退和真实请求失败。原数据及验证范围见[计划](../exec-plans/completed/2026-10-31-daily-regressions.md)。



### 2026-11-14 Ultra第二轮隔离源码试用

2026-11-14。Ultra第二轮已交付隔离源码试用G（Ultra base＋80ms完整数字零块），Head不默认启用，试用配置关闭日语CTC固定串联；CTC实现/模型与原日常保留。7配置、原45日语＋1合成英语开发、另一集120秒及全部21父窗口锁定比较完成，锁定热态G约0.80s/旧组合9.03s。76项定向、正常试用入口34项及生产导出12项通过；17段原音的离线复查页已验证。没有人工边界/试听结论，任意跨parent拼接仍有3120ms分歧，精细词字、真实游戏/目标说话人/跨题材与耐久未确认。评估器父区间修正与旧失败均保留，不宣称无限制门通过。当前日常、共享HEAD/index和用户资料未改，不公开发布。

实现所有权位于独立分支codex/ultra-round2-20261114。recognition/ultra_local_head.py保留原保护并逐槽位记录，word-only选择进入缓存身份；zero_padding.py只剥离完整的精确数字零块，保留原始PCM/hash，以input_pcm_start_ms将样本原点只加一次，不删低声或VAD静音。显式实验设置由storage/settings.py保存，schema_version仍1；工坊使用当前GUI设置校验推理回执，避免默认context错误拒绝G配置。scripts/ultra_trial.py隔离用户数据/QSettings并复制指定工程后打开；现有日常不被替换。声学评价与原始概率在acceptance及脚本中，未把代理告警加入产品。


## 2026-11-14 原Qwen入口的Ultra升级协议

qwen_aligner是唯一基础版用户入口，只有Ultra文件完整且实际推理就绪后才迁移qwen_alignment_profile=ultra-v5；无marker的冻结旧任务仍是官方权重，其他已选后端保留。qwen_upgrade记录文件stamp、解释器、模型/revision与真实推理receipt；旧官方文件不能当Ultra就绪。原模型文件不删除。

每个item携带原文span、素材/音轨/说话人（已知时）、parent、绝对PCM样本范围、有效范围、人工padding及局部映射。批量输入仍是独立音频+文字；显示邻接不授权拼prompt。只有原ASR来源和文字连续性均验证才可regroup，Studio分开渲染item保持独立。

Ultra base使用显式unit-peak float64除法再float32、不重采样/限幅，并加自有80ms模型padding。仅剥离调用方明确声明且实际逐样本为零的padding，不根据响度或未知零块裁切。一次局部重试优先已验证原ASR parent加既有300ms上下文，否则有界自然上下文1000ms；接受缺失端点仍要求另一端或两个原词span在80ms格点内相符。原始候选、接受测量、局部重试、显示回退分开保存。整句START/END独立于首末字符局部零宽，细切无证据仍不提供。

相同模型eval状态、音频tensor实际内容/shape/dtype/device与全部mask/kwargs匹配的一对word/char pass允许复用音频encoder结果，两个文字前向仍分别执行；请求结束清空。Head默认关闭，显式选择时沿用严格回退。

候选整句落入另一parent时拒绝，不clamp；已安装官方权重可做显式、逐行计数的内部兼容，保留pure_configured_attempt与实际effective_model_identity。CTC专用实现与固定串联、默认下载/卡片/打包清单退出；历史设置字段只兼容读取，完整旧包与显式离线脚本可回放旧对照。最终替换状态以计划和实际普通入口回执为准。


已进入本机原入口，最终证据与未确认细节见[本轮完成计划](../exec-plans/completed/2026-11-14-ultra-inplace-upgrade.md)。


### 工坊选项对象与有效快照（2026-11-15）

卡片、摘要、选择弹窗/下拉与提交共用alignment_readiness.effective_snapshot，包含显式Head要求及真实任务；base-only操作仅解除实验要求，不改其他后端。固定Qt下组合框不使用model.item返回包装，仅按QModelIndex更新flags；结构不变时保留行、持久索引和原信号阻塞。详情流程控件和布局项以页面为生命周期，只更新文字/显隐，所有可显示控件创建时有明确父级。输入保护不变。


## 2026-11-16 AI失败补救日常

失败补救在普通批次完成后运行一次，按具体协议升级同一快照的思考；预算、缓存和取消按任务归属保留。主机修订半批补救时remaining_fallback_batches仍计入未完全救回的批次，避免提前清除首页回退提示。


2026-11-21。數字前綴、量詞、可靠詞內邊界與懸空成分進入 AI 斷句必要校驗。保留歷史來源證據供工作台定點重跑。 [實測](../../releases/daily-sentence-bunny-recovery-20261121/README.zh-CN.md)


## 2026-11-21 独立文字识别

FireRed AED／LLM 与时间轴所选 Qwen 对齐分开。独立识别保留实际模型、角色、音频范围、原文和执行状态。工作台按当前字幕范围投影候选，并提供原始上下文。 [诊断及验证](../../releases/daily-subtitle-evidence-20261121/README.zh-CN.md)


## 2026-11-21 定向断句重试

短中文字幕的重试回执记录被拒断点、原因和可验证备选。模型审核了本地方案时，记录为本地提出、AI 验证。数字单元超过硬限制且没有合法断点时留原文和待办。 [真实回放](../../releases/daily-combined-recovery-20261121/README.zh-CN.md)
