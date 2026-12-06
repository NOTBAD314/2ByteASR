<!-- local-daily-studio-zero-lag-20261207:start -->
2026-12-07。播放状态（暂停、播放、空隙、待切、等跳转）由 `playback/transport_coordinator.py` 的 `TransportCoordinator` 统一持有，`_playback_mode`、`_seek_hold_active` 等旧名称只转发到它。时间轴静态画面按变动区域补画；单次波纹、撤销或重做先整体平移切点后的画面，160 ms 后再精确重画（`studio/timeline_static_ripple.py`）。万条双语工程的编辑走不可变字幕版本，直接读 `project.cues` 会退出这条快路径，只读请用 `projects/document_read.py` 的 `read_cues`、`find_cue`。[对比与剩余事项](../exec-plans/active/2026-12-06-studio-zero-lag-and-cut-loop-fix.md)
<!-- local-daily-studio-zero-lag-20261207:end -->

2026-11-29。波紋剪輯保留未改的字幕資料。只整體平移的字幕沿用不可變的文字、詞時間與樣式資料，僅改顯示區間。涉及相鄰字幕交界校正的資料仍完整重建。長工程效能按實際快捷鍵到已提交畫面的時間量測。 [日常版本與抽樣結果](../../releases/local-daily-1.2.1-20261129/README.zh-CN.md)

2026-11-29 源码续修。编辑完成后发布真实时间轴画面，随后更新复核统计。时间日志由独立顺序写入器保存，跟随播放复用同尺度的复核标记位图。实验滚动预览的单轨合成由同一进程产出音画，切点提前解码，已换轨的出声和画面代次由视窗控制器退休。 [验证范围](../../sources/p0-round6-edit-followup/docs/exec-plans/active/2026-11-round6-local-121.md)

<!-- daily-stability-20261129:start -->
2026-11-29。工作台在首次显示遮罩后方的内容前恢复已保存的分栏宽度。兔白的完整贴图套件在提示页与工作台同一坐标下接替静态原画。GUI 分批发布贴图，独立有界子进程持有 Qt 音讯装置。 [版本与实测](../../releases/daily-stability-20261129/README.zh-CN.md)
<!-- daily-stability-20261129:end -->

<!-- realtime-cut-20261128:start -->
2026-11-28 实时流实验。主轨资格通过后，Studio 按需启动一个源解码和封装工作进程。本机连续 NUT 流使用工程时间，播放器持续消费其中的画面与 PCM。语义相同的计划更新复用当前流，内容改变仍需重新定位。播放器恢复用当前工程位置重新映射到源片段。兼容播放和导出继续沿用原有路径。 [实现与实测范围](../reports/archive/2026-11-28-realtime-cut-playback.md)
<!-- realtime-cut-20261128:end -->

<!-- cut-startup-bunny-candidate-20261128:start -->
2026-11-28 隔离候选。版本化播放计划可准备同画面格式的主轨剪辑预览。可复用片段按工程顺序拼接，mpv 和原独立 PCM 端点共享工程时间。后台工作按媒体范围及音频路由承接当前计划，导出图仍从原始素材计算。该路径处于实验开关内，现行日常的播放路径继续生效。 [实现与测量](../reports/archive/2026-11-28-cut-startup-bunny.md)
<!-- cut-startup-bunny-candidate-20261128:end -->

<!-- daily-vm2-bunny-sfx-entry-20261127:start -->
2026-11-27。進入工作台時會把待載入模組分批接續匯入。工程庫依畫面內容判斷卡片是否需要重建，封面背景使用高斯模糊並按實際畫面大小快取。兔白的動作和碎念共用音訊輸出與開關。 [Windows 實測](../../releases/daily-vm2-bunny-sfx-entry-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-sfx-entry-20261127:end -->

<!-- daily-vm2-cover-studio-recognition-20261127:start -->
2026-11-27。相連原片區段在同一播放器繼續播放，刪除片段的剪點改用不蓋靜態截圖的跳轉。開檔時允許與片段起點相交的前一幀作為就緒證據。 [驗收](../../releases/daily-vm2-cover-studio-recognition-20261127/README.zh-CN.md)
<!-- daily-vm2-cover-studio-recognition-20261127:end -->

<!-- daily-vm2-bunny-paint-20261127:start -->
2026-11-27。兔白的預先縮放貼圖保持平滑轉換。道具、貼紙和眼鏡上的向量圖形在各自的繪製範圍啟用抗鋸齒。 [逐幀實測](../../releases/daily-vm2-bunny-paint-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-paint-20261127:end -->

<!-- daily-vm2-tutorial-fit-20261127:start -->
2026-11-27。新手教學採用主視窗尺寸開啟，寬版問題卡顯示課程要點。首頁取圖前，工作台入口會同步封面排版。 [實測](../../releases/daily-vm2-tutorial-fit-20261127/README.zh-CN.md)
<!-- daily-vm2-tutorial-fit-20261127:end -->

<!-- daily-vm2-bunny-scenes-20261127:start -->
2026-11-27。兔白從辨識、結果、校對和匯出畫面的可見狀態更新提示。校對批次由正式工作程序回報，採用字幕建議仍由使用者操作。 [實測](../../releases/daily-vm2-bunny-scenes-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-scenes-20261127:end -->

<!-- daily-vm2-tutorial-questions-20261127:start -->
2026-11-27。「說明 → 新手教學」以使用者問題列出課程。學完仍在既有 onboarding 狀態留下章節記錄，清單只顯示個別課程是否看過。四堂課以隔離示範工程練習。時間軸軌道超出可見範圍時，軌名區的滾輪與 Shift 加滾輪都捲動軌道。 [視窗實測](../../releases/daily-vm2-tutorial-questions-20261127/README.zh-CN.md)
<!-- daily-vm2-tutorial-questions-20261127:end -->

<!-- daily-vm2-bunny-cursor-motion-20261127:start -->
2026-11-27。兔白的姿勢、拖放物理和閒置走動共用畫面節奏。首頁預先載入頁面時會讓開場及互動動作先執行。 [視窗實測](../../releases/daily-vm2-bunny-cursor-motion-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-cursor-motion-20261127:end -->

<!-- daily-vm2-save-grouping-performance-20261127:start -->
2026-11-27。正式工程的分塊 JSON 編碼使用專用縮排路徑，沿用排序、字串轉義與既有存檔格式。 [實測](../../releases/daily-vm2-save-grouping-performance-20261127/README.zh-CN.md)
<!-- daily-vm2-save-grouping-performance-20261127:end -->

<!-- daily-vm2-startup-home-layout-20261127:start -->
2026-11-27。首頁第一次繪製後，啟動畫面先補做頁首密度和首頁欄位的排版，再把取圖交給開場動畫。 [實測](../../releases/daily-vm2-startup-home-layout-20261127/README.zh-CN.md)
<!-- daily-vm2-startup-home-layout-20261127:end -->

<!-- daily-vm2-bunny-pounce-20261127:start -->
2026-11-27。兔白收起對話時可由待機計時器做小動作，游標取樣共用待機限制。拍打按鈕只改畫面，保留原座標與點擊行為。 [實測](../../releases/daily-vm2-bunny-pounce-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-pounce-20261127:end -->

<!-- daily-vm2-bunny-card-nap-20261127:start -->
2026-11-27。工程庫會提供可見的工程卡片給兔白。打開工程後，兔白縮小並在字幕列表或工具面板尋找休息位置。位置檢查包含時間軸、影片、文字編輯與側欄控件。[實測](../../releases/daily-vm2-bunny-card-nap-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-card-nap-20261127:end -->

<!-- daily-vm2-bubble-rough-cut-20261126:start -->
2026-11-26。文稿粗剪打開時佔用剪輯助手內容區，三步各控制項都能捲到。原因按鈕暫存被保留的標記，回復時只重新啟用該類。確認剪掉後由原時間軸撤銷記錄還原。專名與方案卡可獨立切換詞庫、人名和樣式。 [視窗實測](../../releases/daily-vm2-bubble-rough-cut-20261126/README.zh-CN.md)
<!-- daily-vm2-bubble-rough-cut-20261126:end -->

<!-- daily-vm2-bunny-keychain-20261126:start -->
2026-11-26。問問兔白在對話框內預留便條區域並逐步寫入。拖起角色會收起對話框，落地仍保留頭頂泡泡。點擊泡泡可在角色身旁還原對話。 [實測與回退](../../releases/daily-vm2-bunny-keychain-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-keychain-20261126:end -->

<!-- daily-vm2-ja-playback-20261126:start -->
2026-11-26。mpv 的暫停命令只有在目前仍有媒體時才附帶定位。清除工作台媒體後仍送出暫停，重新載入使用新的播放起點。 [實測與回退](../../releases/daily-vm2-ja-playback-20261126/README.zh-CN.md)
<!-- daily-vm2-ja-playback-20261126:end -->

<!-- daily-vm2-bunny-guide-20261126:start -->
2026-11-26。問問兔白的抓點擺動、重力落地與部件彈簧由 `design/bunny_physics.py` 計算。拖曳時對話卡跟著角色移動，放手後保持卡片的錨點。觸摸回饋由 `app/bunny_touch.py` 接手。 [實測與回退](../../releases/daily-vm2-bunny-guide-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-guide-20261126:end -->

<!-- daily-vm2-storage-launch-20261123:start -->
2026-11-23。閒置快取維護移到低優先順序的背景程序，開啟工程時暫停清理。啟動字標和音波時間軸置中，隨較大的視窗放大。設定視窗開合由 300 縮短到 220 毫秒。已換入本機日常，候選 970 項、原入口 961 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../../releases/daily-vm2-storage-launch-20261123/README.zh-CN.md)
<!-- daily-vm2-storage-launch-20261123:end -->

<!-- daily-vm2-motion-20261123:start -->
2026-11-23。首頁頂欄切頁時保持按鈕位置，模型工坊、術語庫與識別記錄保留目前模型組合。工作台開關面板時讓影片一起移動，彈窗用較短的整窗動效。已換入本機日常，候選 960 項、原入口 960 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../../releases/daily-vm2-motion-20261123/README.zh-CN.md)
<!-- daily-vm2-motion-20261123:end -->

<!-- daily-vm2-timeline-cards-20261123:start -->
2026-11-23。時間軸的視訊與音訊片段按來源上色，兩種剪接點有不同標記。相連影音共用軌道標頭，音量讀數移到標頭。已換入本機日常，候選 828 項、原入口 828 項 Windows 視窗及輸出檢查通過。 [實測、完整來源與回退](../../releases/daily-vm2-timeline-cards-20261123/README.zh-CN.md)
<!-- daily-vm2-timeline-cards-20261123:end -->

<!-- daily-s5-subtitle-repair-20261121:start -->
2026-11-21。工程可編輯與音訊可播放分開驗證。可編輯的工作台在原畫面及字幕就緒後開放，播放由當前傳輸世代的音訊條件控制。詞庫校對在背景檢查開始前重新顯示已保存結果。 [實測與回退](../../releases/daily-s5-subtitle-repair-20261121/README.zh-CN.md)
<!-- daily-s5-subtitle-repair-20261121:end -->

<!-- daily-paid-refinement-20261121:start -->
2026-11-21。無同軌重疊的說話人編輯跳過顯示交接重算，只有受影響字幕建立新修訂快照。已存交接仍沿用恢復路徑。兔白工程工具沿用正式事務及保存回調，詞庫學習與兔白使用相同的資料根。 [本次日常](../../releases/daily-paid-refinement-20261121/README.zh-CN.md)
<!-- daily-paid-refinement-20261121:end -->

<!-- daily-motion-handoff-20261121:start -->
2026-11-21。兩側面板的真實分隔器布局在覆蓋之下先提交。可用的舊畫面覆蓋到新過渡層首次繪製後，終點才移除最後快照。指定工具視窗的快照與真實控制項在同一原生視窗繪製。 [實測與回退](../../releases/daily-motion-handoff-20261121/README.zh-CN.md)
<!-- daily-motion-handoff-20261121:end -->

<!-- daily-page-transitions-20261121:start -->
2026-11-21。Studio 的原生載入面保持既有交接，顯示時將首頁左區或已裁切的工程卡片座標交給共用過場。工程庫重開同一檔案時，會檢查工作台是否仍持有該工程。 [實測、完整來源與回退](../../releases/daily-page-transitions-20261121/README.zh-CN.md)
<!-- daily-page-transitions-20261121:end -->

<!-- daily-vm2-cumulative-20261121:start -->
2026-11-21。字效構圖、動態樣板和字幕本身的文字標記由同一套 Web 字幕渲染路徑處理。說話人姓名樣式隨工程儲存，可一步撤銷。 [實測、完整來源與回退](../../releases/daily-vm2-cumulative-20261121/README.zh-CN.md)
<!-- daily-vm2-cumulative-20261121:end -->

<!-- daily-vm2-launch-track-motion-20261120:start -->
2026-11-20。字幕軌頭可拖曳重排，順序寫入工程的 speaker_track_order。多選原文字幕跨軌時按相同列距一起移動，單次提交時間和軌道。
<!-- daily-vm2-launch-track-motion-20261120:end -->

<!-- daily-vm2-launch-tutorial-project-r2-20261119:start -->
2026-11-19。開工程時切片規則在背景查找。波形和縮圖按間隔更新時間軸，保留點選和播放等操作的即時繪製。 [實測、完整來源與回退](../../releases/daily-vm2-launch-tutorial-project-r2-20261119/README.zh-CN.md)
<!-- daily-vm2-launch-tutorial-project-r2-20261119:end -->

<!-- daily-vm2-editor-recognition-20261119:start -->
2026-11-19。字幕草稿提交後可帶選取範圍進批量替換。匯出使用自有工程快照及脫離原工程的資料。 [實測、完整來源與回退](../../releases/daily-vm2-editor-recognition-20261119/README.zh-CN.md)
<!-- daily-vm2-editor-recognition-20261119:end -->

<!-- daily-vm2-dialog-tutorial-20261119:start -->
2026-11-19。對話框隱藏前先接住畫面，較大對話框在進場時分段顯示。Windows 10 以原生區域處理圓角。教學中心用編號路徑標出建議下一章及所選章節。 [實測、完整來源與回退](../../releases/daily-vm2-dialog-tutorial-20261119/README.zh-CN.md)
<!-- daily-vm2-dialog-tutorial-20261119:end -->

<!-- daily-vm2-sidebar-motion-20261119:start -->
2026-11-19。共用側欄的頁面切換時保留側欄，左右滑動各區塊並在快照上移動高亮。工作台與原生影片繼續沿用畫面交接。 [實測、完整來源與回退](../../releases/daily-vm2-sidebar-motion-20261119/README.zh-CN.md)
<!-- daily-vm2-sidebar-motion-20261119:end -->

<!-- daily-vm2-native-caption-20261119:start -->
2026-11-19。可分離的單字幕進退場可由瀏覽器靜幀經 Qt 變換後編碼。多字幕共用、貼邊裁切、不支援的動效與原生編碼失敗時，由瀏覽器逐幀繪製。 [實測、完整來源與回退](../../releases/daily-vm2-native-caption-20261119/README.zh-CN.md)
<!-- daily-vm2-native-caption-20261119:end -->

<!-- daily-vm2-page-motion-20261119:start -->
2026-11-19。工作台原生影片與頁面切換共用跟隨主視窗的透明覆蓋視窗。換頁完成後再淡出舊畫面。 [實測、完整來源與回退](../../releases/daily-vm2-page-motion-20261119/README.zh-CN.md)
<!-- daily-vm2-page-motion-20261119:end -->

<!-- daily-vm2-export-performance-20261119:start -->
2026-11-19。普通字幕的光柵匯出以原始幀接入最終編碼。進退場動效間的固定字幕畫面可以使用靜幀。 [實測、完整來源與回退](../../releases/daily-vm2-export-performance-20261119/README.zh-CN.md)
<!-- daily-vm2-export-performance-20261119:end -->

<!-- daily-vm2-startup-warmups-20261119:start -->
2026-11-19。Windows 主視窗在顯示前恢復大小和位置，由各視窗套用自己的主題樣式。 [實測、完整來源與回退](../../releases/daily-vm2-startup-warmups-20261119/README.zh-CN.md)
<!-- daily-vm2-startup-warmups-20261119:end -->

<!-- daily-vm2-performance-20261119:start -->
2026-11-19。切頁以已繪製視窗交接。一般畫中畫用 FFmpeg 疊加，依輸出幀序號開關，色鍵與混合模式仍走光柵合成。 [實測、完整來源與回退](../../releases/daily-vm2-performance-20261119/README.zh-CN.md)。
<!-- daily-vm2-performance-20261119:end -->

<!-- daily-vm2-polish-20261118:start -->
2026-11-19。首頁和工作台共用圓角文稿向導元件，工作台使用工程既有的字級時間。字幕列表和工具面板以快照滑動，佈局只在開收時更新。 [實測、完整來源與回退](../../releases/daily-vm2-polish-20261118/README.zh-CN.md)。
<!-- daily-vm2-polish-20261118:end -->

<!-- daily-vm2-bunny-report-20261118:start -->
2026-11-18。智慧修軸優先使用已測詞時間。背景補測固定在原工程與原字幕，套用後與時間修改共用一次撤銷。 [實測、完整來源與回退](../../releases/daily-vm2-bunny-report-20261118/README.zh-CN.md)。
<!-- daily-vm2-bunny-report-20261118:end -->

<!-- daily-vm2-motion-followup-20261118:start -->
2026-11-18。可見原生影片需要以獨立的滑鼠穿透視窗承載淡出，視窗失焦或尺寸改變時回收覆蓋層。側欄隱藏只抓取側欄區域，動效預覽按可見清單分批準備。 [實測、完整來源與回退](../../releases/daily-vm2-motion-followup-20261118/README.zh-CN.md)。
<!-- daily-vm2-motion-followup-20261118:end -->

<!-- daily-vm2-ai-transitions-20261118:start -->
2026-11-18。轉場在真實頁面上疊加不攔截輸入的快照。Studio 原生影片可見時略過頁面淡出；開啟側欄時使用短暫簾幕，視訊區尺寸直接到位。 [實測、完整來源與回退](../../releases/daily-vm2-ai-transitions-20261118/README.zh-CN.md)。
<!-- daily-vm2-ai-transitions-20261118:end -->

<!-- daily-vm2-bunny-context-20261118:start -->
2026-11-18。兔白近期提示只在本次執行保留，有界收錄已遮蔽的錯誤和識別狀態。開始聊天與實際讀取時檢查既有權限。回答完整性與介面名稱各可觸發一次重答。 [實測、完整來源與回退](../../releases/daily-vm2-bunny-context-20261118/README.zh-CN.md)。
<!-- daily-vm2-bunny-context-20261118:end -->

<!-- daily-vm2-companion-media-20261118:start -->
2026-11-18。兔白的常駐提示共用本機 onboarding 狀態，文字回答的詳情卡走既有工程會話。錯誤提示讀取及提交均檢查診斷權限。素材拖放與一鍵加入共用落點規劃及單步撤銷，圖片走既有幀素材管線。時間線只為實際存在的音軌分配列。 [實測、完整來源與回退](../../releases/daily-vm2-companion-media-20261118/README.zh-CN.md)。
<!-- daily-vm2-companion-media-20261118:end -->

<!-- vm2-premium-motion-20261118:start -->
2026-11-18。首頁以 GUI 事件迴圈分段準備設定與工坊，Studio 在建立子控件前安裝完整頁面樣式。全域事件分發讓合適的滑輪及按壓事件共用動畫，既有縮放、原生觸控板事件和減少動態效果設定走其原路徑。隱藏工坊刷新時保留首頁已明確選擇的可用模型。 [實測、完整來源與回退](../../releases/daily-vm2-premium-motion-20261118/README.zh-CN.md)。
<!-- vm2-premium-motion-20261118:end -->

<!-- vm2-bunny-smoothness-r2-20261118:start -->
2026-11-18。兔白浮动载体用带余量的 Windows 遮罩覆盖移动中的角色，静止时收回到角色矩形。聊天卡在连续跟随时不反复提升浮窗层级。字典和角色图层在后台准备，保存提示按角色身体范围计算圆底中心。 [实测](../../releases/daily-vm2-bunny-smoothness-r2-20261118/README.zh-CN.md)。
<!-- vm2-bunny-smoothness-r2-20261118:end -->

<!-- vm2-grouping-keyboard-20261118:start -->
2026-11-18。字幕编辑的 E 在普通播放中可从旧选区切换到当前字幕；明确选择的语言层与审核锁定继续有效。跟随编辑首次打开时先初始化工具，再绑定字幕。
<!-- vm2-grouping-keyboard-20261118:end -->

<!-- editor-review-interaction-20261117:start -->
2026-11-18。编辑与审核快捷键修复已进入本机日常。独立文档游标定位单处代称，F直接写当前草稿，E/Enter/按钮共用确认；审核红字采用可撤销局部命令并原位更新，退出不依赖剩余建议数。正常生产建置与Build Truth、候选及原入口实测通过，完整首页直接前驱可回退。 [使用、完整源码与回退](../../releases/daily-editor-review-interaction-r2-20261118/README.zh-CN.md)。
<!-- editor-review-interaction-20261117:end -->

<!-- vm2-home-layout-20261117:start -->
2026-11-17。首页由app/ui.py将多余高度分配给模型卡并保持内容与术语紧凑；home_studio_entry.StudioEntryPin在右卡完整显示时跟随其底部。ui_recognition在extra_large档按宽/高较小比例以5%步进增长名称、说明和图标，最大1.4倍，缩放切换保留字号记录，短窗回到原密度。工程和设置格式未变。
<!-- vm2-home-layout-20261117:end -->

<!-- vm2-bunny-harness-p2-resume-20261117:start -->
2026-11-17。当前日常包含兔白多行与多附件、下一步选项、按需工具说明、受读取及记忆权限控制的操作历史，同时接续播放头持续居中。文本预算/摘要在app/bunny_attachments.py，聊天流程在bunny_chat.py，操作历史在bunny_audit.py，按参数权限在bunny_tools.py和bunny_permissions.py。
<!-- vm2-bunny-harness-p2-resume-20261117:end -->

<!-- playhead-center-20261117:start -->
2026-11-17。准星作为独立持久视口开关，由studio/subtitle_navigation.py保存playhead_centered；workspace初始化并在project_controller水合后应用，playback_flow逐次调用center_playhead复用微滚缓存。普通选中不发布seek，手势/编辑持有保持。[决定](../adr/2026-11-17-persistent-playhead-center.md)。
<!-- playhead-center-20261117:end -->

<!-- vm2-universal-control-20261117:start -->
2026-11-17。兔白增加应用内控件树快照、按钮/值与已注册快捷命令。ui_set和同步编辑命令进入已有撤销记录；确认绑定具体控件，新快照使旧编号失效，重名须给编号，未知按钮等待确认。通用快照和新历史入口遵守已有读开关；密码值不发送。历史结果打开后明确切到完成页，工程仍经原保存保护打开。未改变工程或设置格式。
<!-- vm2-universal-control-20261117:end -->

<!-- vm2-bunny-persona-vision-20261117:start -->
2026-11-17。app/bunny_persona.py與bunny_lore.py管理兔白個性與按題選取的自身資料；bunny_chat.py在每題附會話狀態，接收剪貼簿/圖片拖放，送出前同步工程並檢查看圖能力。新對話或工程切換會丟棄舊待送圖片並重設情緒；聊天歷史只留文字。bunny_vision.py負責有界JPEG與縮圖，providers/provider_input_budget.py為bunny_chat允許最多3張有界圖片。看圖能力仍依所選提供商及模型判斷，不改用戶資料契約。
<!-- vm2-bunny-persona-vision-20261117:end -->

<!-- vm2-bunny-harness-glossary-20261116:start -->
2026-11-16。兔白复用本地MCP词库函数；长任务、网页工具和授权文件夹有边界，词库/文件写入等待确认。词库内容变化会使旧确认失效，撤销校验完整词库后还原原始元数据，拒绝清掉后续手工修改。术语文件和AI整理进入同一预览/保存流程。[完整交付](../../releases/daily-vm2-bunny-harness-glossary-20261116/README.zh-CN.md)。
<!-- vm2-bunny-harness-glossary-20261116:end -->

<!-- export-reveal-20261116:start -->
2026-11-16。导出完成页定位成片改经system/file_manager.py调用Windows的SHOpenFolderAndSelectItems，显式管理COM与PIDL释放；不再把资源管理器作为隐藏后台子进程启动。系统定位失败时用QDesktopServices打开父目录，双路失败保留清楚提示；成功重试清除旧提示。原输出文件存在性检查保留，工程与设置契约未变。
<!-- export-reveal-20261116:end -->

<!-- vm2-tutorial-centre-20261116:start -->
2026-11-16。教学中心只选择章节并返回；MainWindow在中心关闭后启动GuidedTour。目录11章，旧整条教程保留all入口；chapters_done/tasks_done扩展现有onboarding/state字典，工程及识别结果格式保持。GuidedTour.live排除练习任务，关闭时释放。独立章节复用示范工程；临时词库按新建唯一ID清理，兔白示范回答不联网、不计费、不保存聊天。教学辅助按钮在浮动字幕编辑器被外点收起后重绑示范cue；普通编辑器外点规则保持。展开卡片重新滚动，紧凑审核指向真实可见校对条。[来源与检查](../../releases/daily-vm2-tutorial-centre-20261116/README.zh-CN.md)。
<!-- vm2-tutorial-centre-20261116:end -->

<!-- vm2-bunny-vision-20261116:start -->
2026-11-16。用户改动层在用户资料user-overlay目录中，与可替换的程序文件分开；样式附加到具名控件，文字通过i18n映射，长期说明加入兔白prompt。所有兔白长期改动都先确认，脚本保存为关闭且另有总开关；API_VERSION=1，启动Shift安全模式、加载崩溃标记与版本不兼容暂停保留用户内容。历史按数值revision排序，恢复前读完目标脚本，避免保留上限清掉正在恢复的内容；停用停止api.every定时器，其他脚本影响/修改需重启。看图仅QApplication自有窗口、排除兔白聊天，长边1280JPEG、默认关闭，不写用户聊天图片，只随下一请求发送；原生视频子窗可能黑色。校对条保留现有命令和键盘行为。[本批来源与检查](../../releases/daily-vm2-bunny-vision-20261116/README.zh-CN.md)。
<!-- vm2-bunny-vision-20261116:end -->

## 2026-11-16 兔白字幕工具、步骤引导与工程聊天

新增工具统一经过bunny_tools与bunny_permissions；修改按当前权限待确认或执行，收费另守allow_paid。明确采纳的文字修改使用MODEL_ADOPTION，不进入人工纠错学习并保留人工保护与撤销。聊天按工程隔离，关闭记忆/保存开关不恢复或保存，清空后失效已有窗口副本；关闭字幕读取不带学习原词。[完整来源与实测](../../releases/daily-vm2-bunny-round4-20261116/README.zh-CN.md)。

## 2026-11-15 兔白记忆与知识库、AI补救和动效窄面板

兔白记忆位于独立用户资料bunny/memory.json，习惯与知识库分列、条数/长度有界且拒绝常见密钥形态；它们会随聊天发给所选文字AI。记忆关闭时不加入prompt与旧聊天历史，只指路不允许记忆写删。收费AI操作默认等待帮我做，仅auto且allow_paid才直接执行，确认仍绑定工程/选区。设置页可查看删除习惯和知识库。动效入/出场标题宽度依文字测量分配，窄到放不下全名时保留秒数，参数卡允许换行。状态说明随参数滚动，固定底部保留范围和语言，为完整效果卡留出真实可见空间；验收检查全父级visibleRegion，避免局部视口通过却仍被父级裁切。

## 2026-11-15 保存弹窗更紧凑，推荐改为贴纸

保存确认仍由ProjectDirtyGuard调用SaveChangesDialog。布局将兔白圆底与问题并排、按钮图标和名称同排；推荐贴纸放在对话框层，按钮move/resize与对话框show时定位，透明鼠标属性让按钮命中保持。Enter保存、Esc取消，明确不保存时按已有规则清本工程恢复点。没有改变用户工程或设置契约。

## 2026-11-15 兔白工具、权限与撤销

app/bunny_tools.py只注册有名工具，GUI线程负责视图与可撤销命令，后台线程只读有界摘要；bunny_chat.py按有界轮次传递结果，确认修改绑定工程、选区、撤销历史与首页选项。异步回答发现上下文改变即停止操作；延后窗口复核代次和权限。bunny_permissions.py在onboarding既有扩展状态里保存三档动作权限及字幕/诊断读取开关，旧查询与后台执行也复核；关闭读取时新问题不重发之前聊天历史。首次费用隐私说明改用新的notice键，让已有用户看到字幕/译文读取变化。

工具撤销记录具体QUndoCommand身份及栈位置，首页设置记录修改后选项，拒绝覆盖后续不同编辑；原工程关闭后给出提示。AI中途失败保留已经执行修改的撤销入口。验收bunny_agent_audit由正常editor_background显式开关调用，仅操作隔离工程，模拟提供商不外发请求。工程/识别结果/settings schema保持；真实云端回答质量另验。

## 2026-11-15 动效与兔白

2026-11-15。caption_style/motion_timeline_ui.py拥有阶段/把手/播放头，motion_inspector_ui.py保持短窗可滚动参数与三列卡片；app/bunny_manual.py与bunny_lore.py提供固定操作知识，bunny_puck.py使用角色矩形mask覆盖层。projects/project_dirty_guard.py清理明确丢弃工程的恢复点；studio/studio_ai_menu.py接既有I/O区间入口。正常窗口新增检查由acceptance/motion_timeline_audit.py在verify_editor_background.py的显式开关下运行；兔白沿verify_bunny_delivery.py。完整源码以sources/CURRENT.json为准。
不保存只清理本工程的自动恢复与其指纹伴随文件，正式保存字节保留。工程/结果/settings格式不变。

## 2026-11-15 候选焦点与后台工程

2026-11-15。候选改为Shift+F选择、Shift+A/D循环、Shift+E即时采纳、Shift+S回同一正文，旧数字绑定退役。批量视频可靠保存后逐个开放校对，其余继续后台；整批收尾不重存已交付工程，人工文字、时间、切割和删除保留。已接续最新保存/恢复日常并换入原2ByteASR.exe；候选与原入口各44项核心、各44项缩放检查及实际327秒WAV/MP4导出通过，同GUI SHA、自然退出0。源码旧断言与实体IME/多屏、真实ASR/云端和耐久限制分列，公开安装包未更新。完整实现边界见[当前源码架构](../../sources/completed-20261116/editor-background-20261115/source/docs/architecture/studio.md)及[本次交付](../../releases/daily-editor-background-20261115/README.zh-CN.md)。

<!-- vm2-prompts-architecture-20261115:start -->
2026-11-15。ProjectDirtyGuard仍统一save/discard/cancel，SaveChangesDialog/CandyPrompt共用CandyChrome和RoundedWindow；RecoveryDialog保留原recover/saved/ignore/cancel控制器协议。effective_recovery_policy将未明确选择的旧默认ask解释为auto，显式设置用recovery_policy_chosen标记，工程与恢复数据格式不变。任务及用量窗保留原单实例非模态行为，BunnyPuck拖动/抛掷跟随聊天卡片，功能指向飘移不搬动卡片。完整来源见sources/CURRENT.json。
<!-- vm2-prompts-architecture-20261115:end -->

<!-- vm2-app-events-20261115:start -->
2026-11-15。design/app_events由QApplication持有，监听者声明事件类型，最近注册优先且首个消费结束；已移除、重新注册或销毁的旧注册在当前事件中也被跳过。受管Studio完整样式仍由theme_scopes拥有；加载/工程库退役监听、就绪编辑器恢复、关闭释放。当前完整源码由sources/CURRENT.json定位，共享旧代码与原索引保持。
<!-- vm2-app-events-20261115:end -->

<!-- model-loading-daily-20261115:start -->
2026-11-15。工程阶段ID、重复QSS/重入防护和按项坏缓存恢复随累计日常进入原入口。原access violation唯一根因仍待稳定复现；本机正常窗口、切A/B/关闭和万条合成工程的通过不能代替原事故复现。[本轮实测与回退](../../releases/daily-model-loading-project-stability-20261115/README.zh-CN.md)。
<!-- model-loading-daily-20261115:end -->

<!-- vm2-volume-icons-architecture-20261115:start -->
2026-11-15。TrackGainMixer每轨推子与真实解码输入峰值，待改轨共用预览，gains_command一次提交/整体撤销，取消恢复。三步ProjectLoudnessPanel保留原测量基线与导出链，试听独立；自绘LoudnessButton和SecondaryRolesButton按主题着色，AskBunnyButton独立接原兔白聊天。正常窗口、完整冻结及原入口验收对应同一运行来源。
<!-- vm2-volume-icons-architecture-20261115:end -->

<!-- vm2-caption-press-architecture-20261114:start -->
2026-11-14。CanvasCaptionPress命中当前发布且可见的字幕像素，暂停播放意图、选择字幕并跟随原译图层；原linked保持。实测边界准备后沿既有位置浮层与变换事务处理同次手势，Qt忽略事件回传有防重入。SelectionGeometryController在同工程/字幕/语言、暂停且可见的捕获期间保持测量，自身预览退休场景token不会丢失手势；释放、Esc与对象切换沿既有事务守门。
<!-- vm2-caption-press-architecture-20261114:end -->

<!-- vm2-bunny-moves-architecture-20261114:start -->
## 2026-11-14 兔白动作与确认操作

app/bunny_puck.py管理独立载体的拖拽、无重力反弹与飘回；design/bunny_moves.py提供动作与贴纸，由BunnyMascot绘制。bunny_chat按等待、查阅、输入、完成和闲置触发反应，教学声音随心情变化。bunny_actions白名单仅跳页面和改下拉框，用户点击「帮我做」才执行。hardware在工作线程查询配置，首次发送前说明发送范围；诊断与硬件错误不传原始路径、密钥或字幕原文。正常入口验收位于acceptance/bunny_chat_audit.py。
<!-- vm2-bunny-moves-architecture-20261114:end -->

<!-- vm2-usage-architecture-20261114:start -->
## 2026-11-14 API 用量日历

usage_dialog通过后台线程读取原usage_ledger SQLite；范围、日期、步骤和问题筛选叠加，顶部费用/请求数跟随实际可见记录。未知费用单独标明，全部未知显示未知，旧任务无task_label仍按工程或时间命名。日历45天鼠标拖选，步骤计数使用现有WrapLayout适应窄窗；复制原始记录、CSV和既有open_usage入口保留。task_label只作可选附加记录，不改变费率、表结构或字幕工程。正常窗口验证由acceptance/usage_dialog_audit.py与scripts/verify_usage_dialog.py从MainWindow进入。
<!-- vm2-usage-architecture-20261114:end -->

## 2026-11-14 编辑卡与视频链接

当前修订在tmp/editor-download-20261114/source。CaptionEditorWindow只移动完整浮层避边，不翻转候选、正文与操作栏。CaptionEditorPanel按Qt文档光标矩形和viewport坐标定位向下箭头；每处候选保留文字标记，光标/点击选择目标，完整选项以换行和有界滚动呈现。编辑器候选取消审核卡的8处显示上限；普通审核卡继续原限额。原译目标和异步修订守门不变。

编辑器的Shift+1/2/3使用shortcut_registry中的三个独立命令，兼容数字和!/@/#事件；只消费有效单代词目标，排除组词、自动重复和其它输入框。候选点击与按键共用_replace_editor_pronoun和_stage_caption_patch，当前值不写事务。默认Shift+P已退出，旧持久默认读取时失效，不直接改用户配置。正文草稿、确认与工程撤销仍各自沿用原事务边界。

主页和Studio链接按钮共用LinkDownloadController。完整LinkDownloadDialog构造期间先占所有权，重入只保留待导航页；已显示时只聚焦。相同URL/网络参数/前端的进行中解析合并，结束、失败或取消后释放。耗时解析继续在既有后台线程，同一完整窗口显示进度和错误。原单击空窗事故尚未复现，单实例防护不等于已证明其原始根因。

<!-- task-candy-20261114:start -->
2026-11-14。任务状态仍由studio_task_progress.SubtitleTask按原字幕ID计数；studio_task_panel以结果计数筛选、原因卡及三栏详情呈现。计数使用既有WrapLayout适应窄窗，较早任务由菜单访问。headline共同提供面板和工具栏摘要，保留Ultra窗口/缓存/局部重算统计。正常窗口验收在acceptance/task_panel_audit.py与scripts/verify_task_panel.py。
<!-- task-candy-20261114:end -->

2026-11-12：本轮原MG、统一ToolTip请求策略及独立主页诊断已进入日常，继承R5，产品605a755df4b3。Tooltip只按触发事件处理；小人/声音和主动界面保留。诊断带参数/后台/可选资料/原子发布边界、已有用户目录默认位置和屏内初始尺寸。完整来源、帧/产物、安装与回退见[交付](../../releases/daily-clean-ui-original-mg-support-20261112/README.zh-CN.md)。

<!-- vm2-ui-20261112:start -->
2026-11-12：四处界面增量已与最新日语日常合流。字幕阅读卡、筛选数量、待确认数与序号跳转复用既有对象与事务；范围、预设、套用方式集中，阴影以不透明度0关闭且保留隐藏兼容状态。窄栏范围按每列文字计宽，滑杆图示随主题更新。新的显式15秒定位/角色门与校对版本保护保持，不恢复旧持久居中开关。
<!-- vm2-ui-20261112:end -->

<!-- speaker-board-20261112:start -->
2026-11-12。当前日常以 sources/daily-japanese-workspace-20261112 的实现为准。其 studio/studio_speaker_board.py 负责四分区、等宽次要角色列与拖放输入，studio_speaker_manager.py 拥有用途、分组、合并及名字事务；右侧复用 SpeakerCard。工程和设置格式不变。[实现及验收](../../sources/daily-japanese-workspace-20261112/docs/exec-plans/completed/2026-11-12-speaker-manager-board.md)。
<!-- speaker-board-20261112:end -->

## 2026-11-12 一次定位、紧凑分组与通用校对

同日日常已合流当前字幕胶囊：subtitle_navigation._sync_cue_capsule按稳定选择查询列表序号并缓存状态；studio_workspace将波纹合并/删除放在播放组左侧，居中/起点/终点为右侧图标。studio_toolbar_layout最后折叠cue组，维持播放组对齐视频中心。显式图标读当前活动选择，Alt+J保留编辑器绑定；原快捷键和命令事务不变。最终同EXE与原入口的45/22项及三宽度已验，见[合流日常](../../releases/daily-japanese-cue-pill-20261112/README.zh-CN.md)。

subtitle_navigation._locate_selected_subtitle读取活动原译对象的真实工程起点，经既有_seek/CaptionSeekPreparation完成最新请求；WaveformTimeline.locate_subtitle_start一次设置合法15000ms横向窗，时间/像素使用实时内容区宽度，不触碰Y几何。固定工具区的次要角色菜单与组箭头拥有展开权；reveal_cue不再展开，折叠标题没有子字幕命中区域。subtitle_visibility.layer_visible持有独立@secondary组门，公共翻译轨按speaker过滤。此处替代下方11月11日的开关/半屏留白语义。

glossary_proofread仅在本地词库匹配时检查词库门，通用AI和重试不依赖词库。recognition_review_import按保存来源段/字符范围导入已有结果，proofread_identity验证疑点身份；不执行新请求。translation_review从独立原文快照取得按时间排序的跨人邻文，写回核对正文、原译地址及上下文版本；失败/取消保留提案，局部重试只处理失败项。subtitle_lineage可只读导出完整链路。见[所有权决定](../adr/2026-11-12-subtitle-location-group-and-review-lineage.md)。

## 2026-11-11 字幕导航与播放头居中（历史语义，已由上节替代）

时间线工具栏的「选中定位并居中」保存到既有studio_preferences.selection_centered，独立于工程。subtitle_navigation持有工程/会话、cue ID与原译层，持有明确选择的编辑身份，独立于居中开关和播放位置；预览活跃集合继续来自时钟。起止动作jump_cue_boundary由shortcut_registry统一管理，默认Alt+J，旧自定义占用时选空闲备用键；E字卡帮助与按钮提示随改绑更新。

WaveformTimeline在普通单击松手后发出cue_navigation_requested，移动阈值、裁切和指针事务拒绝导航。居中复用_follow_scroll与overscan，内容区排除固定轨头，首尾各容许半视口留白，实际seek仍有界。人工滚动持有视口，明确定位或恢复播放释放。两个导航共用_seek与既有CaptionSeekPreparation/PlaybackClock，挂起请求的最新毫秒用于快速往返判断；导航不创建工程保存、全量字幕重建或独立时钟。

[身份与输入决定](../adr/2026-11-11-subtitle-navigation-and-centered-view.md) · [验证与范围](../exec-plans/completed/2026-11-11-studio-centered-navigation.md)


## 2026-11-11 原译层独立显隐与编辑身份

字幕轨道眼睛是一条可撤销的单轨状态变更；原文以speaker_id、生成译文以translation:<target>保存。双语展开前保留仍有可见层的父cue，展开后按层过滤。PlaybackCaptionCache与CaptionScene只准备/等待实际可见对象，允许译文独立存在；命中和ASS/导出读取同一决定。E尊重明确cue/layer/track/语言，缺译文和多选不隐式换层。Windows VideoViewportHost提供稳定原生裁剪父窗，Qt几何立即同步，渲染发布在下一GUI轮仅执行最新请求。

详见[身份与显隐所有权](../adr/2026-11-11-subtitle-identity-and-layer-visibility.md)及[执行计划](../exec-plans/active/2026-11-11-recognition-bilingual-integrity.md)。


<!-- editor-integrity-20261111:start -->
## 2026-11-11 编辑会话与机器建议

CaptionDraft以稳定字幕/工程/语言层、edit_session_id和revision持有草稿。Shift+1/2/3与候选共用单代词替换，保留选区与确认事务。textChanged先更新草稿/当前场景覆盖；建议在拥有者QTimer按会话修订交付，旧控件另有行版本，关闭后取消。E跟随的被动时钟采样和显式导航分开，暂停时旧播放代次不会清空新目标。

CaptionEditorPanel先用实际字体计算正文/工具条/候选/标识的完整布局，CaptionEditorWindow再按预览/屏幕逻辑坐标统一摆放。候选固有宽度不依赖受限视口，长候选可换行滚动；阴影使用QGraphicsEffect.boundingRectFor。该浮层不参与字幕在视频中的碰撞分配。

轨道图持有有效锁，legacy EditSequence只投影它；旧工程缺图时保留真实保存锁，新空工程未锁定。关联切割检查涉及的V1/A1素材范围，保留同一事务及撤销。机器文本保护位于subtitle_rules/machine_text_policy.py，识别观察的归属和原始窗口位于recognition/asr_source_evidence.py。缺归属的混合参考只留诊断；有效SuggestionOption带可回溯来源。current_issues用规则版本重评旧待处理建议，人工决定指纹继续保留。

显示连续链继续按说话人、流、角色及素材边界选择后继；跨人短尾只在发声先后已有依据时收口，真实/未知重叠保留。详见[草稿、锁与建议归属决定](../adr/2026-11-11-editor-drafts-and-suggestion-ownership.md)。
<!-- editor-integrity-20261111:end -->

<!-- ui-style-repair-20261111:start -->
## 2026-11-11 完整窗口样式继承

theme_scopes仅协调完整窗口所有权，不再解析或筛选QSS。MainWindow、Studio与应用设置使用Qt原生层叠，父容器及子控件内联样式保持；Studio独占主堆叠时延后隐藏主页更新，显示前补齐。工作台继续排除应用界面缩放。后台图片、分批构造/提交和加载提示保持。样式解析告警和三个主页面实际像素成为冻结/原入口验收门禁。
<!-- ui-style-repair-20261111:end -->

<!-- theme-loading-20261111:start -->
## 2026-11-11 主题与加载响应

工作台面板/源监视器、工程GUI提交、首次文字适配及布局尺寸按约4ms合作边界推进；QWidget、播放器和QPixmap保留GUI所有权。工程reader预建译文可读性与连续链索引，媒体元数据晚到仅在字幕版本未变时复用旧索引。工作台复用、取消generation与最新目标提交规则保持。

主窗、工作台与设置按堆叠页/控件分支持有QSS，可见分支优先，隐藏分支显示前补齐；同主题跳过重复工作、交互请求最后一次生效。独立弹窗持有自身主题。小人原26层与时钟不变，QImage后台准备，最多2worker/4个待准备尺寸/4项24MiB缓存，GUI共享QPixmap。

loading_faces集中状态，loading_font应用级只注册一次MaokenAssortedSans，仅用于加载提示，不影响工程/导出字幕。实际原入口已验，冷库和万条仍有长帧。[所有权ADR](../adr/2026-11-11-ui-theme-scopes-and-loading-work.md)与[交付/边界](../../releases/daily-theme-loading-20261111/README.zh-CN.md)。
<!-- theme-loading-20261111:end -->

## 2026-11-11 布局前的交接与当前问题

显式DisplayHandoffPreview按分类说明编辑显示与声学事实。RepairDisplayHandoffsCommand复用相同回执，以sync_caption_words=False提交；撤销尊重人工保留，重做恢复原计划，原声学词时间保持。

project_open_preparation在建立修订快照前应用有界显示收口。StateTransaction只在字幕提交或可见性变化时重算相关邻域，再统一发布时间、布局和QC失效；没有逐条工程保存。当前问题复用原指纹和确认事务，ASREvidenceRule先筛归属、局部范围与独立模型，同模型重复及Current不投票。拦截提议、缺证据、短回应留诊断。词库与ASR同一局部建议合为一个决定，详情将重复术语的全部位置放在同一组。

列表常驻说明同时显示字幕条数和问题项数；无字幕待试听及工程说话人问题继续由独立入口持有。快照必须在正常prepare后扫描；直接load尚未恢复来源/词映射，不能与截图数量比较。详见[决定](../adr/2026-11-11-ai-boundaries-and-editorial-handoffs.md)。

## 2026-11-11 显示连续性与位置租约

display_continuity统一200ms微缝与500ms候选上限。较大间隙需要同一表达来源证据，锁定轨道、人工边界、素材跳切和最长显示时长参与筛选。Cue起止继续表示现有显示区间，发声与词时间保留在原证据中。自动尾留使用既有可扩展元数据记录基线显示区间、结果、理由和阶段，缓存及工程保存保留该回执。

最终链路先保护原声学收尾，再统一映射帧边界并衔接显示。前结束与后开始使用同一值及半开区间，合法尾留再次经过保护时仍可识别。timing-v18只更新派生显示策略，上一轮group-v66和quality-v5继续生效。

continuity_layout按轨道、说话人和字幕角色识别明确的局部后继。位置短时租约、当前文字可见性分别处理。新进入者围绕固定实例分配，同一时刻续接优先，安全单人入口恢复紧凑。组件由实际重叠与竞争进入构建，单人长链远跳使用局部索引。最多预读64个后继和5秒局部高度包络。

预览、ASS后台及视频使用实际字体文件墨迹统一度量，并计入描边、阴影、背景和动效包络。完整计划在导出分流和裁切之前产生，混合静态/动态分流及片段继承该计划。可见性过滤在显示、布局和导出共用。衔接入口保留单次可撤销事务，多选限定内部范围，单选作为焦点仍处理当前工程，长批次可取消。

源码与逐项验证见[完成计划](../exec-plans/completed/2026-11-11-display-continuity.md)。

## 2026-11-10 字幕实例固定布局与工程审核

collision_layout以视频坐标内的字形、描边、背景及有效阴影构建可见边界，组间净间距为1080p下8px。阴影采用8/255 alpha对应的高斯边缘，原三倍模糊半径属于纹理分配。双语原文和译文作为一组占位。明确position_locked的人工位置作为固定障碍。

开始事件为新实例选择最近可用位置，结束事件释放占位。实例整个半开区间[start,end)只保存一个位移。ProjectCollisionLayout按render的mapping/visual修订及轨道可见性建立轻量重叠分组，仅依次处理已到达的开始事件。每帧查询只返回当前实例的缓存位移。PreparedCaption携带临时布局结果，SceneRasterizer执行；ASS、静态高级与混合导出复用layout_schedule。工程保存继续持有人工基础位置。

全部标记已检查复用current_issue_decisions。每个问题记录input_version、evidence_version、resolved、reviewed_keep_current及UTC确认时间，并记录字幕reviewed版本。IssueDecisionsCommand一次AUTOSAVE事务、一次列表刷新和整工程计数更新，时间轴标记依据同一决策对象重绘。准备好的审核视图只在QC对象、QC修订和规则版本一致时采用；后续内容或证据变化按现有局部失效重新判断。决策随工程保存，撤销与重做整批恢复。

详见[布局归属决定](../adr/2026-11-10-stable-caption-instance-layout.md)与[完整验收](../exec-plans/completed/2026-11-10-stable-captions-bulk-review.md)。

## 2026-11-10 中文范围重断句

实际AI断句菜单由QThread执行refine_cues_with_llm(boundary_only=True)。make_ranges限制相邻、说话人、音源/轨道/翻译归属、样式与锁定边界，repair_chinese_range复用识别质量层。模型keep也接受完整短句检查，失败时允许有回执的本地修整。长请求窗口在完整原范围的坐标中联合验收。

build_range_replacement使用原字幕时间包络及可靠词边缘，RefineCuesCommand统一提交字幕、证据回执和译文merge/split快照。译文估计保留来源历史，撤销恢复原记录。手动剃刀的边缘在既有caption_timeline实例记录protected_start/protected_end，保存重开继续保护。旧工程缺少语言记录时复用既有文本检测，显式选择仍优先。详见[执行计划](../exec-plans/completed/2026-11-10-chinese-complete-expression.md)。

## 2026-11-10 审核条与任务状态

WaveformTimeline._sync_scrollbars的视口通知包含可见起点、缩放和内容边界。横滚与播放跟随共用通知，TimelineOverview直接复用时间到像素映射。它按数据版本缓存标记，只在视口或审核数据变化时查询可见字幕，播放头单独变化不会枚举字幕。原250ms定时器只承担数据检查和独立播放头补绘。

字幕列表、红黄标记、当前问题、审核队列和可采用建议共享current_issue_view。新人工确认记录evidence_version，已有决定保持兼容。普通来源、覆盖记录与未人工看过分别作为诊断和进度。语音范围在独立窗口按区间ID统计，多选确认无语音使用可撤销的metadata命令。结束后取消按钮由实际运行状态关闭，局部恢复显示对应进度与停止操作。

## 2026-11-10 时间轴当前片段复核条

TimelineOverview复用WaveformTimeline.visible_cues及时间到像素映射，与当前可见起点、跨度和宽度共同缓存。缩放、横滚与窗口尺寸变化触发重绘，跨视口边缘的字幕按可见部分绘制。点击接受轨道内容区，拖动绑定按下时的时间范围，再由现有set_visible_window约束平移。原视频首、中、尾视窗及实际Ctrl/Alt滚轮入口均在正常窗口验收。

## 2026-11-10 字幕修改与术语审核分开提交

studio_cue_controller的人工编辑和批量替换经collect_manual_edit进入待确认账本。采集失败保留字幕事务，撤销只撤回候选证据。AI应用、重识别、导入、样式时间和字幕结构命令遵守原有来源门，不提交术语学习。Studio复用warm_text_analysis提前加载词典，首个编辑避开词典冷解析。

learning_review_ui集中展示待确认、原文用途、语言与目标库，勾选、查看及保存候选只改变审核状态。单条及多选入库按钮显示操作数量，确认前可编辑规范词、听成和目标。忽略记录持久保留，正式确认后撤销字幕不撤回用户的长期规则。译文纠正保持专用方向词库的人工入口。历史自动行保留原文件字段，未知来源由用户批量审核。[完整决定](../adr/2026-11-10-explicit-terminology-learning-review.md)。


<!-- stability-performance-20261109:start -->
## 2026-11-09 独立候选的四处性能与正确性修订

候选62329c5d沿用当前日常的数据契约。方向术语索引以共享前缀和相同后缀生成等价字面正则，保留原先边界/最长匹配及特殊Unicode、超长词回退；空附加词对复用冻结策略。旧字幕转换在单次不可变输入内复用TokenAlignmentIndex，精确匹配索引与已有IntervalEndIndex共同供无引用旧cue使用，事务外的普通调用保留原路径。

style_recipe.background_padding统一解释标量与CSS顺序1–4边，显式padding_x/y及camel字段维持优先级。LIVE、双语堆叠、Remotion归一化与分辨率投影共用该解释，原始recipe字段继续持久化。MediaAssetLookup只属于一次媒体导入的working副本，保留原列表中最先路径/指纹匹配与一次撤销，查询表随批次释放。

上述变化的实际量化、最终安装入口和仍未达标项见[专项报告](../reports/archive/2026-11-09-stability-performance.md)。
<!-- stability-performance-20261109:end -->

## 2026-11-09 联合日常中的字幕任务规则

本机日常使用d49c0eed来源中的studio-refine-v4，长度与显示换行遵循现行segmentation_profiles及用户输出预算/思考开关。空白分词语言没有原始间隔时保留来源边界，CJK中的纯外文边缘同样保护，避免粘词和误报词内断点。已有空白和CJK连续文本可以在选区内重组，保留原空白的keep结果仍可正常验收。

B2同包与原入口均完成英文无空格、有空格、混合语言以及原有三个断句入口的实际回放。字体、样式、关联译文、保守时间映射及一次撤销沿已有任务协议。[联合计划](../exec-plans/completed/2026-11-09-ai-tasks-home-b-daily.md)。

## 2026-11-09 AI 断句与字幕任务面板

本轮源码位于当前工作分支。sentence_refine_contract 负责字符串感知的完整 JSON 提取、重复字段拒收和候选边界编号。sentence_refine_ranges 负责稳定原文范围、同人物重组、受保护边界、长单条的核心窗口、逐字符重建和保守时间映射。sentence_refine 保留既有 rhythm API，Studio 三入口均以 boundary_only 调用。

任务以启动时原字幕 ID 计数。SubtitleTask 区分校验通过、写回、无需调整、失败保留、取消未执行和识别建议待采用。StudioSubtitleTaskMixin 负责运行身份、工程归属、展开/收起、主动定位和定向重试。SubtitleTaskPanel 使用 QAbstractTableModel 按可见行取值，200ms 刷新合并，顶部入口 500ms 更新摘要。已保存断句记录可以随工程重开查看。

RefineCuesCommand 通过一次事务提交所有有效范围并形成一次撤销，复用 caption_replacement_receipts 保存来源。分段译文继续引用父记录，完整译文不会逐条复制。写回前比对原文、时间、人物、样式、证据和收据版本，切工程、编辑或取消会拒绝旧结果。单条重新识别先固定工程和模型，展示读取、局部音频准备、模型等待和结果校验，完成后等待用户采用建议。

[协议和归属决定](../adr/2026-11-09-studio-subtitle-task-ownership.md) · [实际检查与限制](../exec-plans/completed/2026-11-09-ai-subtitle-tasks.md)。

## 2026-11-09 字幕导出与当前显示正文

本轮固定源码位于共享根下tmp/issue-remediation-20261109/source，以下模块路径相对该源码根。SubtitleSnapshot只读取声明数据字段，捕获当前剪辑映射并按引用选择证据，拒绝半提交事务。任务持有一个marshal数据版本，工作进程一次物化和标准化，语言层和人物视图共享校验所需数据。旧编辑对象和Qt运行态由GUI持有。

SubtitleExportTask通过本应用的专用CLI、私有管道和进程所有权管理格式化、原子候选、回读与发布。窗口定时器只读取结果，关闭和销毁发出协作取消，切工程后不应用旧界面结果。任务前缀临时目录和校验Memo按生命周期清理。SRT元数据、重名策略与显式部分发布回执沿用。

punctuation_style中的original现表示不添加标点并去掉语句问叹号。旧设置值和工程schema保留，cue.text与译文记录保持可编辑文稿。原生预览、普通列表、人物预览、语言层和压制快照调用同一有效策略，JSON分别给出原文与显示索引。URL与记录术语沿既有保护路径。

分类按钮与列表共用当前查询及范围。当前问题稳定身份去重，缓存绑定工程、规则、语言和相关输入，后台及预算分片检查过期版本。人工确认按内容保存，样式修改保留QC内容版本。

<!-- caption-caret-split-20261108:start -->
## 2026-11-09 浮窗文字光标切割

本机0.9.7日常与双平台发行来源采用同一套光标切割模块。CaptionSplitSession复用现有字幕替换命令，将正文修改与连续切割暂存在工程内存中预览，确认时形成一次工程撤销。取消恢复本窗口涉及的字幕及关联记录，窗口内可撤销切割和切换前后段。暂存期间自动保存延期，手动保存沿原规则先提交浮窗。

浮窗拥有自身C事件。普通模式允许c/C输入，显式切割模式处理单次C并拦截长按重复和继续传到主时间轴的事件。按钮采用无焦点点击，保留插入光标。组字与提交期间沿编辑框的输入法状态守门，Shift+Enter保持换行。文字选区、首尾、单侧空白和不完整Unicode字素位置返回提示。

caret_split.plan_caret_cut复用cue_word_alignment与text_split的可靠字词边界。正文改变后禁止继续使用旧字符下标，改按当前非空字素比例估算并明确标注。播放头校准需要用户主动开启，且两边各满足50毫秒最小时长。新cue继承原字幕属性并分配独立ID，时间在同一切点衔接。没有原译位置映射时，完整译文保留一次并保存整句参考及待对齐标记。

列表增量替换受影响行，时间轴更新相关索引和缓存，预览沿现有字幕资源失效流程。Windows最终同包及原入口各53检查、云端GUI33与编辑保存通过，Mac同DMG在两系统各完成53检查。实体输入法候选窗、原用户完整长片和耐久仍待补验。[实际范围和限制](../releases/0.9.7.md)。
<!-- caption-caret-split-20261108:end -->

<!-- translation-vad-joint-daily-20261108:start -->
## 2026-11-08 译文修订进入联合日常

方向词库快照、完整名称校验、旧AI译文待更新与迟到结果守门随联合日常部署。全量、选中、补翻与失败重试复用原翻译引擎、cue ID、人工保护和撤销事务。真实窗口检查覆盖故障cue重试、正常cue保留、字幕像素、保存重开和SRT，原文与时轴保护通过。

Studio VAD使用安装目录worker和显式30秒分块，轻量降级与正式FireRed回执分列。本轮同时保留语音缺口界面与Qwen断句验收。[实际范围与全部限制](../../releases/daily-translation-vad-joint-20261108/README.zh-CN.md)。
<!-- translation-vad-joint-daily-20261108:end -->

## 2026-11-08 语音缺口的工程状态

工作台识别状态条显示仍待恢复的缺口数，列表提供项目时钟跳转和现有单范围识别面板。源时钟通过识别快照及当前剪辑映射，速度变化和删段分别处理。范围替换命令同时保存账本前后状态，部分文字保留剩余范围，空结果保留既有字幕并记录失败尝试。元数据沿现有工程持久化，schema版本保持。

# 逐帧键盘入口与真实位置回执

## 云端字幕 AI 的思考策略（2026-11-25）

字幕断句、校对、翻译、术语和后台 AI 工作在最终 HTTP 组包前调用 `providers/reasoning_adapter.py`。该模块把按模型范围保存的模式转换成目标协议支持的字段，兼容 Chat、Responses、Anthropic Messages 和 Gemini 原生生成。协议选择和模型支持状态来自服务地址、模型与显式覆盖。已知不能关闭的模型在本地提示；用户明确选低档才发低档。未知服务器的无参请求显示未识别关闭协议。

`ProviderSnapshot` 冻结识别任务使用的设置与有效策略，翻译和词库缓存键也纳入该策略。定向重试、并发客户端和自动批次修复沿用原模式。兼容错误保留状态，缺少思考 Token 继续记未知，显式零与正数分开。API 用量账本按实际发出的 HTTP 尝试统计，费用依据已知服务商费率，思考计入原接口的输出用量。 [架构决定](../adr/2026-11-25-cloud-reasoning-policy.md)



2026-11-06：#11 的逐帧操作继续由既有 PlaybackClock 和时间映射拥有时间，不增设一个播放头或固定毫秒步长。

两条逐帧命令的重复资格在shortcut_registry。Qt/native共同派送并按原生消息时间去重；编辑、输入法、模态窗口、焦点和页面所有权仍先于命令。每次最多一个真实帧请求；忙定位最多保留一个初始按键，长按重复不积压，失焦/换页/其它输入会撤销等待。

播放器线程读取准确暂停位置后执行frame-step/back-step；逐帧暂停不附带旧位置seek。真实观测按epoch/generation验证后以显式位置变化接纳暂停回退，再沿原映射更新时钟、时间轴、时间码、字幕和跟随视口。

同源剪切片段的边界通过真实seek抵达保留段。候选位置使用源帧率与现有序列映射，真正落点仍取解码PTS；非整数落点不能被圆整的seek目标替代。其它用户输入会结束该边界确认范围。VFR、多素材和变速切点没有新增保证。

[执行与验收](../exec-plans/completed/2026-11-06-github-issues-11-15.md)

# Subtitle Studio 架构（播放 / 视觉双渲染 / 编辑导出）

<!-- translation-vad-20261108:start -->
## 2026-11-08 独立候选的译名校验与补翻范围

本节实现位于 `tmp/translation-vad-20261108/source`，以已安装 0.9.6 R9 为基底。全量、选中、补翻和失败重试继续使用同一翻译引擎、cue ID、人工保护和撤销命令。补翻范围按当前文本框词对的只读快照计算，避免刚改译名的字幕仍按旧 done 状态被跳过。

词库变化后，只把原文确实命中且既有 AI 译文未满足当前映射的字幕标成待更新。已经合规的旧译文保留，人工译文保持人工状态。任务运行期间规则变化时，迟到结果保留旧摘要并被现有写回守门拒绝。规范译名和明确允许的目标别名均可通过校验，目标别名可在现有译文词库编辑器中维护。

智能口播优先使用安装目录 `workers/firered_vad_worker.py`，显式传 30 秒分块并校验实际执行回执。“仅静音”直接按全局窗口网格从 WAV 分块计算 RMS，保留原阈值和重叠语义。原文、译文预览、工程持久化与 SRT 继续从既有译文记录和展示层读取。

[本轮计划与实际窗口验证](../exec-plans/completed/2026-11-08-translation-vad.md)
<!-- translation-vad-20261108:end -->

<!-- studio-hidden-caption-20261107:start -->
## 2026-11-07 隐藏页面首屏字幕准备

StackOne隐藏页由MainWindow解析最终矩形。外层矩形相同而视频仍为空时继续既有settle；隐藏字幕准备复用position_overlay.sync_to_video，保留页面隐藏。CaptionScene所有权返回语义保持，presentation memo加入真实content rect，几何补齐后的同一暂停cue重新提交实际令牌。Readiness仍核对真实token/rows/像素回执。三个旧失败/新通过回归与强制StackOne、raster caption源码运行分列，Mac原生最终回执继续独立核对。
<!-- studio-hidden-caption-20261107:end -->

<!-- studio-first-show-cover-20261107:start -->
## 2026-11-07 文件首开时的原生遮罩层级

首次MainWindow Show会创建并重排原生内容子窗口。加载会话在合法代次的handoff尝试中先raise已有Qt子遮罩，再保持原有窗口归属、顶层子序、完整绘制、几何/区域、alpha和input lease证明。旧失败/代次先返回。通过后才调用on_present，回调和后续原生祖先重排仍重查遮罩，避免首Show阶段永远等顶层条件直到超时。R6正常CLI工程首开由被动startup-project验收等待真实工程ready，覆核原入口和可见Default桌面日志。
<!-- studio-first-show-cover-20261107:end -->

<!-- studio-search-lag-20261107:start -->
## 2026-11-07 连续编辑、稳定快照与后台持久化

当前0.9.6日常由独立打包源bac31328构建。搜索保留原子TextSnapshot、内容依赖键、6ms分批、可取消正则进程和ABA/会话检查。E有效确认只形成一次undo事务、标记工程版本、更新局部预览并通知恢复调度，草稿身份与结束状态防止focusOut重入。译文比较沿既有clean_translation，原文保留实际空白。

PersistenceQueue共享正式与恢复写入锁，每页一个活跃写任务、一个最新待处理正式请求，目标路径锁跨队列保护。GUI单次捕获不可变DTO，工作线程只接触稳定数据。N持久化回执核对对象、会话、undo与恢复代次，再决定clean或保留N+1 dirty。Ctrl+S、导航、识别启动、结果返回和MCP job均等待真实结果续接，失败保留恢复与重试。恢复默认3秒空闲、30秒最长调度，自定义偏好保持。

正式/恢复缓存只在encoder及不可变对象身份一致时借用已编码块，内容签名继续检查直接修改，上限2个正式目标/3个恢复目标。存在更晚恢复候选时，即使当前内容回到旧正式版本，也执行正常原子写入重建正式顺序。紧凑JSON仍完整重写，备份、临时文件、刷盘和原子替换沿用原契约。

WaveformTiles按完成缓存的真实覆盖判断终态，跨EOF的短尾和静音/空白可完成。真正partial过期时保留旧图等待替换，完整图块提交后清除partial。同native-A前后100帧serial32→130改为10→10，最终同包及原入口复验通过。人眼反馈、性能未达与工具限制见[最终Windows交付](../../releases/daily-studio-edit-save-r7-20261107/README.zh-CN.md)。保存边界见[持久化约定](../adr/2026-11-07-asynchronous-studio-save.md)。
<!-- studio-search-lag-20261107:end -->


2026-11-06独立源码修订：逐帧重复策略归shortcut_registry，Qt/native入口按消息时间去重。每次只等待一个真实帧回执，忙定位只保留一个初始按键；编辑/失焦/换页可撤销排队。暂停不附带旧位置seek，真实帧通过原映射更新唯一时钟与原字幕/跟随链。内部删段沿保留序列做真实seek，非整数落点按当前解码PTS而非圆整目标确认。未增加固定33ms时钟或另一个播放头；EXE保持。[验证和未验场景](../exec-plans/completed/2026-11-06-github-issues-11-15.md)。

<!-- joint-candidates-daily-20261106:start -->
## 2026-11-06：长交互与两组导出候选已合入日常

本机0.9.4联合日常固定8fe38174/GUI af632b4e，包含下述会话索引、可见选区、删除复制减量、选择合并与输入空闲回收，同时保留当前部署代理/编辑/术语/颜色/预览修订。完整源构建、最终同包长工程68/编辑137/隐藏41/双语45及四组真实导出26项通过，原入口再验41项。窗口约12分钟、长工程播放观察48秒；性能达标与六小时耐久没有扩大结论。详见[联合日常与完整回退](../../releases/daily-joint-candidates-20261106/README.zh-CN.md)。
<!-- joint-candidates-daily-20261106:end -->

<!-- export-first-auto-20261106:start -->
## 2026-11-06：独立候选的固定代码与字幕资产缓存

本轮固定源来自已验证511c8127日常，未覆盖随后日常。导出固定代码在打包前生成，经内容校验后读取随包bundle；文字、时间、完整样式、素材与字体仍作为数据参数。代码构建、字体/资源与结果各有身份。实际代码/运行依赖每个任务只观察一次，下一任务重新检查；局部资产只依赖参与帧窗口的字幕，重叠组共同渲染，全局WebTheme保持完整组合。Qt静态裁剪PNG也可跨任务复用，绑定完整静态图形、实际字体与几何摘要。

默认自动仍限制最多双路，按已验证native/普通ASS/简单图、可用NVENC、完整成本、内存/显存/临时空间与当前负载选择；高级字幕走专用路线。失败重试保留原视频/音频/字幕和范围，原因进入诊断。未新增常驻worker，最终视频每次完整编码。

直接首活跃帧起绘时，必须先提交并载入字体，再挂字幕、重置字框测量并释放render gate；避免把CSS字体尚未注册时的fallback度量持久当成已就绪。真实RGBA首帧回归覆盖入场/持有/退场。规则和来源见[缓存与自动选路决定](../adr/2026-11-06-export-code-assets-and-auto.md)，最终验收与剩余性能条件见同日计划。
<!-- export-first-auto-20261106:end -->

2026-11-06：双路mux以视频包frame计数超过段结束帧作为消费证明，释放前段；moov不足时核对源身份/大小/mtime并按同一快照重建消费段后回退。新Node导出临时根沿用系统临时卷，进程树关闭后清理bundle/字体/浏览器scratch；静态辅助流保持稀疏，安全MP4/MOV预滚有有界包PTS前驱证明。数据schema与预览/字体/效果引擎不变。[实现、测量及边界](../../releases/candidate-export-video-pipeline-20261106/README.zh-CN.md)。

## 2026-11-06：长工程输入与输入空闲回收

独立候选先提交列表选择，重型检查器/编辑和既有定位协调器延后一帧消费最新选择；项目对象、会话代次和序号拒绝旧回调，键盘/输入法/焦点进入前刷新绑定。复用原Studio输入过滤器给GUI自动回收、项目收尾与暂停回收提供近期输入门，保留128MiB私有增长、低内存及缺读数回退；显式gc.collect和原媒体时钟所有权不变。会话查询复用已维护索引，大选择从可见时间索引取几何，双语排字仅在一次操作内复用。纯删除没有新词证据派生，现存回执不变，翻译模板只处理受影响记录。共享根旧开发树没有替换，具体实现和结果见[候选](../../releases/candidate-long-interactions-20261106/README.zh-CN.md)与[输入/回收决定](../adr/2026-11-06-studio-input-and-idle-collection.md)。

2026-11-05：独立性能候选的普通ASS/native双路由GUI显式选择，按实际路线、NVENC、帧钟、内存和临时空间守门，记录实际路数/原因；会话不足可单路重试。长任务的原点单AAC视频源先复制音轨并核对时钟/格式，既有连续混音再与视频并行，最终copy封装；晚seek、多输入和未证时钟保持原路。小区域8-bit字幕在straight RGBA内合成后才转YUV420，短混合窗扫描每帧完整alpha并绑定MOV摘要；全局/交叠/大区/高位深保守全画布。批内单bundle/browser、2页面，ProRes4帧线程，结束关闭；这些变化不新增用户数据schema。[决策](../adr/2026-11-05-export-audio-and-caption-resources.md)及[交付边界](../../releases/candidate-export-performance-20261105/README.zh-CN.md)。

<!-- cloud-preview-integrity-20261105:start -->
## 2026-11-05：首次轨道控制与可见对象命中

实现位于 `tmp/cloud-grouping-preview-20261105/current-source`，包含当前日常术语/颜色R7。V1/V2为VideoTrack，A1/A2为关联AudioTrack；头部信号仍经video_flow、媒体图撤销事务、播放计划、音频图和合成器。冷导入的mpv首次准备移到一个后台任务；GUI先保存最新轨道状态，完成回调核对工程和加载代次后重新解析当前图。loadfile执行时读取最新aid/volume/pause。首次空primary在建轨后重新确定并填入主序列；波形输入冻结工程/来源/时间映射，不读取后来工程。显隐、Mute、Solo和锁定的既有产品语义保持。

`studio/canvas_visibility` 与SelectionGeometry只针对预览画布，使用当前已发布场景的alpha/bounds及当前时刻、来源存在、轨道和原译文层。空/零alpha/失效结果不能复用上一帧测量；隐藏即撤销拖动、悬停、手柄和命中。场景路径与传统路径统一同步选框恢复；透明填充但描边或背景可见继续有效。视频双击入口也必须命中实际对象。时间轴/列表保留正常选择和撤销，不因预览时钟或缩略文字省略而禁止编辑；鼠标查询只检查当前渲染行，不遍历全工程。

[完成计划与实际窗口证据](../exec-plans/completed/2026-11-05-cloud-grouping-preview-integrity.md)。
<!-- cloud-preview-integrity-20261105:end -->

<!-- daily-glossary-playback-20261105:start -->
## 2026-11-05：完整术语/笔刷与0.9.4日常合流

R7的整库数据筛选、原子参考确认、统一统计、图文换行和六入口笔刷/无过渡编辑器已与0.9.4导出和编辑修订合流。选择反馈按选中cue索引处理，译文拖动仍画在译文轨并保留副本提示；非复制绘制批量提交，框选语义保持。缓存按旧/新像素契约选择命名空间，未变文件的字体/浏览器时间戳在整包提升时保留。数据仍用既有recipe颜色袋，见[效果笔刷决策](../adr/2026-11-04-effect-paints.md)与[合流验证](../exec-plans/completed/2026-11-05-daily-glossary-playback.md)。
<!-- daily-glossary-playback-20261105:end -->

2026-11-05：0.9.4日常导出在同一完成回执内记录准备至原子发布墙钟；常规使用真实seek有界检查，full保留完整解码。简单可证视频图优先filtergraph，复杂图保留精确索引/光栅回退；先排除隐藏和范围外源。混合静态/动效仅在活动时间不交叠且无全局环境层时拆分，同一Remotion DOM/字体绘制静态活动集合，帧格对齐动效窗口。普通ASS/native可显式双段，整段一次音频、copy拼接和最终检查，不改变默认单路。空字幕确认、音频导出和seekable材料保留。[计划与最终证据](../exec-plans/completed/2026-11-05-release-094.md)。

<!-- glossary-playback-20261105:start -->
## 2026-11-05：选择反馈、兼容像素缓存与无过渡编辑器

时间轴选择反馈按现有cue索引直接生成选中项几何；框选仍枚举完整候选，时序预览和轨道锁语义相同，选框批量提交QPainter。未选中项不再为每帧创建Qt矩形。

Qt像素键按真实像素契约选择：旧效果保留v7-affine-line-loop，作者paint和非默认径向范围使用v8-effect-paints。仅旧契约可依次读取v7及R5的v8兼容键，新效果不读旧图；高保真旧纯色/线性保留v6，新笔刷/径向语义变化使用v7。字体路径仍属于签名，跨安装目录不承诺命中。

StyleController拥有一套有界FillEditorDialog，准备阶段完成语言/缩放/布局，reset_draft完整重置本次目标和草稿。编辑器是独立样式表、原生transient owner、WindowModal的Qt.Tool窗口；owner销毁自动拒绝及安全回收。Qt opacity过渡删除，Windows仅对该窗口禁用DWM过渡；吸管临时透明是屏幕采样本身。首个真实可见paint保护短时全堆GC，另有2秒兜底；项目闲置GC等待模态编辑，原内存压力策略与180秒上限保持。见[决策](../adr/2026-11-04-effect-paints.md)及[验证和边界](../exec-plans/completed/2026-11-04-glossary-playback-regression.md)。
<!-- glossary-playback-20261105:end -->

<!-- studio-edit-integrity-20261104:start -->
本轮实现位于`tmp/studio-edit-integrity-20261104/source`，以下实现路径及命令相对该独立检出。
2026-11-04源码修订：字幕删除沿用既有编辑事务。`SpliceCuesCommand`支持稀疏多选，只保存受影响对象；`TranslationSplice`同时移除译文记录和显示映射。统一AV事务也清理自己的关联。`refresh_media_graph`核对字幕集合/编辑代次，字幕改变时更新绘制与命中索引，纯媒体刷新保留索引。

`caption_copy_command`复制完整cue字段、字级时钟与必要关联，UUID副本独立可撤销；原始来源ID不重映射。单独复制生成译文写入已有独立译文轨，避免改动原文。`caption_clipboard`在文字控件外处理对象复制粘贴，Alt沿用统一手势，只在释放时提交。生成译文多选删除经`manual_batch_state`校验全部语言，再用`ApplyTranslationSnapshotCommand`一次提交。

`translation_terms_ui`持有私有草稿，追加/整库删除只作用于高亮项。`translation_terms_import`先完整校验JSON/TSV，再去重与显式选择同源词冲突；不同方向拒混，JSON多库须先指定一份追加或整体新建。取消不提交，确定才调用项目撤销命令或默认设置保存，并失效运行时索引。详见[归属约定](../adr/2026-11-04-caption-copy-ownership.md)与[验收](../exec-plans/completed/2026-11-04-studio-edit-integrity.md)。这些源码变更尚未替换日常EXE。
<!-- studio-edit-integrity-20261104:end -->

## 2026-11-04：Mac暂停帧与可见性交接

Mac0.9.3发布源码固定在专用tag的3f2fda3，与共享开发树分离。Qt视频后端在已暂停且已接受目标帧、没有新seek时拒绝排队的迟到预滚帧，显式定位/播放仍更新；PlaybackClock和既有PCM引擎保留所有权。R2曾接受0秒后被覆盖至0.92秒，时钟仍0，Studio就绪正确拒绝；R3该实际原生问题通过。R4验收另等待加载卡退场、页面/画布/surface真正可见，隐藏画面即使grab有颜色仍失败。最终14/15各41项识别后Studio流程与实际字幕/成片PNG通过；不把原生事件回执等同物理显示延迟。独立源监视器仍沿用Windows创建/音频路径，Mac预览/试听未适配，列KNOWN_ISSUES，未把它计为Mac已完成功能。

<!-- glossary-colors-20261104:start -->
## 2026-11-04：完整词库筛选与效果笔刷

独立修复候选按完整词库先合并正确词卡，再组合分类、正确词/听成关键词和状态；视图只负责虚拟绘制。卡片分类命中独立于编辑。侧栏、页签、标题与整库参考数共用同一统计，显式变更统一失效缓存。单卡、所选及整库确认共用subtitle_core.confirm_reference_terms，一次载入/原子保存，保留别名、来源和既有映射所有权；整库操作排除隐藏和待学习，待学习的逐条确认入口按用户要求移除，候选记录保留。

主功能选择器与原QTabWidget身份/持久化解耦：ToolTabSelector完整图文按6/3/2/1列换行，全部按钮可点；属性标签对齐字段右缘，预设与其他主字段同列，范围计数过长时整组换行。旧隐藏tabbar仅承载现有页签API。

填充、两层描边、背景、阴影、发光均使用FillEditorDialog。效果作者数据在colors.effectPaints，物化到各目标paint及VisualGraph；旧纯色字段保留回退。色标alpha和效果opacity各计算一次，径向radius为最大边半径倍率。底图仅为取色器私有预览状态，取色样例用当前字幕的生产Qt快照；确认走原范围事务，取消不提交。Qt静态/逐字动效及Remotion普通/图形组件共用笔刷语义；高保真缓存更新到v7-effect-paints。吸管临时透明仅用于采样；窗口入出场过渡已在下述后续修订中删除。[数据边界](../adr/2026-11-04-effect-paints.md) · [实现与实际验收](../exec-plans/completed/2026-11-04-glossary-colors.md)。
<!-- glossary-colors-20261104:end -->

<!-- studio-interactions-20261104:start -->
2026-11-04：媒体池外部drop由面板与viewport接收，`ASSET_CATALOG`仅更新资产/存盘，不推进字幕QC/播放或重建时间轴；明确加入仍走完整可撤销的源选段命令。副轨加入不重写主序列。工程与源传输互不隐式暂停，各持有自己的时钟、实例、epoch和原生输出宿主；宿主保留至自己的控制器异步关闭，迟到启动只能结束自己的ticket。

时间轴每帧捕获坐标变换，密集窄原译块批量绘制，文字仍按可见块宽度显示。波形只有一个最新视口准备任务，paint只取有界瓦片；工程切换拒绝迟到结果。媒体图刷新保留未改变的cue索引/文字缓存。校对仅测可见行，分离JSON审核分支一次，GUI采用QC进程已准备的摘要；导航按当前工程/代次恢复视口，隐藏页停止无用刷新。

六个外观入口共用填充工作台，以能力参数保留填充三模式及其他效果纯色；环/平面绘制和命中按实际尺寸居中。阴影沿原RGB+opacity契约适配RGBA，局部recipe接受后来显式颜色修改，样例绘制保留QColor/alpha。[所有权ADR](../adr/2026-11-04-studio-asset-and-source-ownership.md) · [验收与限制](../exec-plans/completed/2026-11-04-studio-interactions.md)。
<!-- studio-interactions-20261104:end -->

<!-- joint-cards-fill-20261103:start -->
## 2026-11-03：词卡与填充合流

词卡使用现有映射模型，members仅在视图分组，整卡编辑仍逐映射写回；原文库与有向译文库保持独立。FillEditorDialog采用无边框调色工作台，数据与样式修改命令保持。FillColorPicker与ColorPickerWidget共用design/color_picker._start_screen_eyedrop，暂时透明保留模态exec，取消不提交，确认只走一次现有范围样式命令。最终日常验证见[联合交付](../../releases/daily-terms-joint-20261103/README.zh-CN.md)。

2026-11-04独立源码：`glossary/glossary_term_cards.py`按实际viewport计算六列上限与四行目标，resize后合并重排；模型/映射不变。CardMetrics以101×77px紧凑卡为基准统一缩放字号、三行槽位、分类胶囊、状态、误识别标签、按钮与内边距，名称保持同一行位。委托只画实际听错映射，完整名称/分类/状态/听错词由ToolTip显示；参考别名仍保留在原数据和搜索。验收在`acceptance/glossary_card_layout_audit.py`，沿正常MainWindow入口，详见[逐项验收](../exec-plans/completed/2026-11-04-glossary-card-layout.md)。
<!-- joint-cards-fill-20261103:end -->

## 2026-11-03：源入出点整框与选段手柄

当前日常67f2ba45的`SourcePointButton`将标签、只读时码和旗子组成一个完整按钮，单击设置边界；双击时码转入编辑状态，Enter以失焦提交一次，Esc恢复编辑前值。`SourceSelectionArea`为选段标题/时长和卡片空白提供拖动距离阈值，启动当前模式的既有`start_drag`。交互控件保留自己的点击语义。

拖放继续沿用不可变`SourceSelection`与工程身份MIME，`SourceTimelineDrop`按落点轨道/时间预演并以`SourceInsertCommand`提交，不用工程播放头代替拖放位置。格式和放置协议未变，错误/锁定落点不提交。实际Qt输入链验证与系统OLE验证分别表述。[同包及原入口证据](../../releases/daily-source-handles-20261103/README.zh-CN.md)。

<!-- terms-color-export-20261103:start -->
## 2026-11-03：原译文术语、取色与导出诊断（独立源码）

原文仍使用glossary_ids，启停另存可选source_glossary_enabled；翻译规则是独立的translation_terminology，明确源词、标准译名、别名、语境和语言方向。项目保存完整选择，主页默认值供新任务使用。旧原文库不推测为翻译表；旧工程未配置新对象时保留原有同语言译文校对兼容。TranslationSource冻结已提交正文，按批检索映射送入实际模型请求，返回后检查指定译名；缓存与迟到写回按相关规则和语言方向逐条核对。

校对继续使用TextTarget和真实record/导入关联。更换库只重匹配对应层的未采用建议，译文写回复用原有批量命令；局部格式与旧拆分显示覆盖通过translation_text_override在手动、批量、AI提交和撤销间保持一致。回执文本为普通字符串。冲突候选只读展示原文、现译文、AI候选和用户约定；不会作为可直接采用的错误替换。

屏幕取色暂时透明保留模态exec，按屏幕原点及图像DPR采样，确认后只提交fill命令。ExportIssue由工作台持有，保留真实cue与投影实例映射，诊断不依赖导出窗口。设置预览与生产预检分开，生产仍检查本次范围/可见轨道/显示层；有意空文确认签入原稿等当前状态，相关内容事务使其失效。不会自动恢复或删除空字幕。

机制见[ADR](../adr/2026-11-03-directional-terms-and-export-issues.md)，实测和原工程缺失边界见[计划](../exec-plans/completed/2026-11-03-translation-terms-color-export.md)。未替换日常EXE。
<!-- terms-color-export-20261103:end -->

## 2026-11-03：源预览双卡片与校对合流日常

固定产品`d22205d0`在当前长工程日常上合入Devin `176a301`和校对交互修订，来源`tmp/capsule-daily-20261103/source`。`StudioSourceMonitor`的标题与两个卡片由`studio_qss`专属选择器统一呈现；宽度小于430px时，入出点和目标轨道竖排、音量进入弹出控件。缩放/平移对象继续持有语义但隐藏可见控件。源选段、加入事务和工程格式保持。低高度仍依靠外层滚动容器，未承诺全尺寸免滚动。

下节校对撤回、文本范围替换和异步恢复决策已进入这份合流日常。当前长工程缓存/跳转/加载修订保留；同包核对只包含本轮预期的11个编译模块改动和3个新增。详见[验收与限制](../../releases/daily-capsule-proofread-20261103/README.zh-CN.md)。

## 2026-11-03：长工程加载与跳转呈现

加载资源就绪后保留表面，等七阶段终态实际绘制及收尾动画结束再交付；重试、取消与工程切换使用独立代次。点动画和进度条都按单调时间计算，16ms定时器仅是请求频率。控件首显前完成布局，编辑器全局事件过滤器在加载时撤下；GUI模块按依赖分段导入，运行指纹等待预载完成。

跳转由 `CaptionSeekPreparation` 协调：播放头先响应，旧媒体时间继续驱动旧字幕；目标原文/译文和视频帧准备完成、上传回执齐备后才一起揭开。覆盖帧使用独立overlay 4，并等待移除回执后恢复播放。请求号、工程/媒体代次控制提交权限，取消不等同线程结束；在用图像与文件由租约保持。HTML保留独立浏览器时钟路径，不承诺相同覆盖协议。

快照、静态帧与磁盘缓存分别按内容依赖复用；字幕文本/译文/实际字体版本/样式/几何改变才失效，动效另按实际工程帧与映射修订取样。缓存预算为快照64MiB/512条、静态场景256MiB/256条、磁盘512MiB/8192条；它们不是整个进程内存上限。范围准备渐进执行，跳转准备阶段即暂停远处任务。时间轴视图展开不重建字幕索引，全景字幕按像素跨度简化，屏幕外轨道跳过细绘；命中与编辑仍用精确时间索引。播放计划从已绑定runtime检查修订，避免每帧调用会遍历全cue的legacy修复入口。

明确单人的确认命令可撤销并保留逐cue原身份、原译文本、时序及样式；全局声纹映射纳入LOCAL命名空间，但自动合并仍保留短样本不确定性。机制及证据边界见[决策](../adr/2026-11-03-caption-content-cache-and-loading-paint.md)和[真实工程计划](../exec-plans/active/2026-11-03-real-long-project.md)。


## 2026-11-03：校对撤回、替换与恢复决策（独立候选）

本轮实现位于 `tmp/proofread-interactions-20261103/source`，基于当前日常固定产品 `8101c140`，共享根源码与日常入口不作同包来源。`studio/text_edit_submission.py` 统一校对/替换提交、实际结果计数和保存关联；`proofread_retention` 的稳定建议身份及实际采用部分随普通 `BatchReplaceTextCommand` 撤销重做，自动重匹配保留已操作的建议。普通替换的 `TextReplaceBinding` 只以文本/轨道/锁/素材上下文判断冲突，后台审核记录与视图书签不使预览无效。

`project_recovery_dialog.RecoveryChoice` 是加载生成器的暂停值。`StudioReadiness` 保存 generation/path，停止推进定时器、异步打开对话框，并在有效选择后恢复；Esc/关闭只取消本次打开。`InputHostLease` 为本次对话框单独登记输入例外，保护工作台其他区域。详见[决定与边界](../adr/2026-11-03-text-edit-and-recovery-choice.md)及[本轮验证](../exec-plans/completed/2026-11-03-proofread-interactions.md)。

## 2026-11-03：媒体池与左侧源素材选段

用户指定源监视器位于左侧字幕列表页签，中央序列画面持续保留。`StudioSourceMonitor`拥有独立mpv、源播放头和每素材I/O状态，不装载字幕/翻译或工程合成；页签、焦点、导出/离开页面时暂停相应传输。视频/音频卡片共用`MediaPoolModel`和代理，委托虚拟绘制；元数据单worker、可见画面复用FilmstripCache，波形单worker/64窗口，旧请求取消或按工程/路径/代次拒绝。

`SourceSelection`把半开源范围、音视频方式与音频序号复制进`SourceInsertCommand`。只读放置规划器同时给拖放反馈与实际提交使用；锁定和碰撞在全部V/A组件提交前拒绝，创建轨/链接与片段一步撤销。主轨同步兼容序列，旧字幕源域投影先冻结当前可见位置；仅视频不自动新建音频组件，独立音频放在已有AudioClip/AudioTrack上。时间线和导出继续消费同一音频图，空工程三种方式不依赖旧`media.path`。FLV源预览复用规范化内容时间服务；第二音轨不借用只含首音轨的音频定位副本。工程schema版本保持，源状态作为可选studio_state随工程保存。详见[归属约定](../adr/2026-11-03-source-monitor-and-selection-insertion.md)和[实际验收](../exec-plans/completed/2026-11-03-source-monitor-media-pool.md)。

## 2026-11-03：工程库生命周期修订

`StudioHubMixin._initialize_library_state` 在任何控件安装事件过滤器前建立封面订阅集合、构建/扫描代次与空视图状态；`_hub_ui_ready` 只表示控件齐备，不能代表列表已绑定。刷新统一经过防重入入口，异常会撤销签名；相同签名仍核对已有控件或有效批次，避免空白页面命中缓存。封面集合在本代重建时先清空，再登记最近编辑与卡片，旧回调只能交付给有效控件和匹配文件版本。

摘要扫描先交付列表，素材存在性检查独立进行，5秒超时后明确提示并拒绝迟到结果；每页最多一个存在性线程，OS文件查询无法强制打断时保留daemon直到自然返回，GUI不join、不叠加任务。查询、筛选、绑定及实际控件数写入 `studio.library` 诊断。加载、空库、无结果、部分异常与整个读取失败有独立显示；失败保留已有列表。

MainWindow 的构建信号绑定具体页面，队列回调绑定加载会话代次；安装到stack失败撤销缓存页面。重试检查已完成的封面回执，不依赖下一次绘制偶然触发。`StudioLoadingSession` 每100ms按单调时钟刷新耗时，终态停止，重试重置。验证使用隔离真实工程，源码、同包和原入口91项完整流程及独立失败重试通过；交付状态见[本轮计划](../exec-plans/completed/2026-11-03-library-lifecycle.md)。


## 2026-11-03：摘要、读取所有权与图像复用

工程库不再为名称/自动封面完整构造工程；有版本的摘要、行字节缓存、进行中读取合并和一个干净工程的独占移交减少重复工作。GUI只处理控件/QPixmap，后台图像边界使用QImage；内容哈希图层跨页保留并按压力回收。加载期间输入拦截不再批量启停整个控件树；事务按已声明分支复制，mpv载入中seek等待匹配file-loaded。工程/识别/设置契约保持。详见[所有权约定](../adr/2026-11-03-library-summary-and-reader-ownership.md)与[验收和剩余项](../exec-plans/completed/2026-11-02-library-studio-performance.md)。

<!-- old-project-export-20261102 -->
2026-11-02（源码）：`studio_workspace` 的“导出字幕”走 `StudioAssFlowMixin.export_subtitles → SubtitleExportDialog`，原文/译文/分轨在对话框选择；“压制成片”与应用内视频导出跳转走 `SubtitleStudioPage._open_render_dialog → StudioExportWorkspace._start → _job → write_export_ass`，再进入静态或高级渲染。工程库负责打开工程，不另设绕过工作台的独立视频导出器。工程为schema=1的`.2byteproj` JSON；读取与兼容恢复分别在`load_project/from_dict/validate`和`StudioProjectController._open_project_steps`。

视频任务自行生成冻结ASS，入口不应把异步`_preview_path`作为前提；该字段在打开/切换工程时清空，编译成功回执才重新赋值。原0.9.0入口在它为空时静默return。源码现在记录`EXPORT_ENTRY/OPENED/BLOCKED/FAILED`，构造失败归还播放器与交互状态并显示原因；字幕窗口记录`SUBTITLE_EXPORT_REQUEST/FAILED/FINISHED`及格式、语言层、说话人范围。日志只在请求/终态记录，不在刷新时刷屏。素材可用性仍由任务范围校验，字幕文件导出独立于素材，未改schema或迁移字段。[验证与边界](../exec-plans/completed/2026-11-02-old-project-export.md)。

<!-- daily-manual-language-20261102 -->
2026-11-02：当前日常已纳入手动源语言优先R3。用户手动选择保留，文字疑似冲突仅汇总观察；只有自动判断可以采用检测结论。有效候选继续处理，真实空结果继续保护旧字幕；保持原语言可复用，改变语言需主动核对。PCM身份/范围、父子任务语言、撤销及译文绑定保持。语言证据与远端请求能力分开记录，本实现不向MOSS臆造language参数。见[决定权约定](../adr/2026-11-02-manual-source-language-authority.md)及[最终日常与验证](../../releases/daily-export-recovery-20261102/README.zh-CN.md)。

<!-- static-export-reliability-20261102:start -->
## 2026-11-02：静态烧录资源与可选导出预览（源码）

`static_caption_export` 先用与LIVE相同的规范化像素绘制静态层；alpha裁剪后，`static_caption_timeline` 只在活动图层变化时按原绘制顺序合成，并在输出帧格上以ceil(start×fps)/ceil(end×fps)实现左闭右开。`ffconcat` 形成一个RGBA输入，FFmpeg只保留一条字幕overlay；源视频在烧录前统一输出fps，避免24→30fps晚一帧。动态图、HTML和图形效果保持原Remotion生产路径，不通过禁用效果提速。相同像素按hash复用，decoded PNG LRU约32MiB，另有单个当前图像/合成缓冲；文件随任务临时目录回收。

FFmpeg进度stdout与stderr分开持续读取；`level+info`标识下只把error/fatal当首错，完整通道文件持有到EOF/任务结束，逐行flush，不用进度填错误正文。退出码非零才失败，`progress=end`不证明成功。`export_failure`区分编码、输入/输出IO、音频容器不兼容和字幕渲染；验证、发布以实际事件标记并保留最后媒体进度，清理错误不能覆盖原始编码异常链。视频帧数/目标fps与全输出out_time分开，后者可受音频或第二路预览影响。

TCP/NUT导出预览是非关键观察者。回调失败继续消费预览帧；导入/解码失败改为排空TCP字节，明确通知并在本任务诊断与receipt保留原始堆栈和最近交付时间。它不能把实际字幕渲染错误当成预览错误忽略；真正底层TCP连接丢失仍可能作为FFmpeg IO失败报告。正常关闭/取消会shutdown并回收线程。核心输出仍完整解码校验后原子发布，失败不覆盖已有成品。

完整glyph渲染显式限制页数，随包Headless Shell至多4页；原进程策略保持，第二个受控预载 `export_bootstrap.cjs` 在当前Remotion Page接口上安装 `navigation_response.cjs`，只对本机bundle入口的null响应进行一次同参重导航并留证。异常、HTTP错误、第二次null仍失败，不改node_modules。该适配随Remotion升级重审。

失败页展示实际阶段、首错、FFmpeg/字幕渲染器退出码、编码器、两种时间及诊断入口。只有明确NVENC错误才提供CPU入口，返回设置复核质量/预设/音频；CQ与CRF相同数值不代表相同画质，不自动换CPU或AAC。

[验收、性能、未验范围与源码检查点](../exec-plans/completed/2026-11-02-static-export-reliability.md)。当前是源码结论；正式b7基底合流及新EXE验收未执行。
<!-- static-export-reliability-20261102:end -->

<!-- moss-empty-recovery-20261102:start -->
## 2026-11-02：候选核对、纯WAV恢复与零结果保护（源码候选）

完成页显示候选/接纳/待恢复/字幕计数，提供实际候选核对窗口；可试听输入范围、选择核对后的源语言复用候选，或明确重新识别异常范围。没有候选或输入身份不完整时直接说明缺什么，不让空结果冒充字幕成功。

纯音频目标不再交给aid=no的mpv加载无视频媒体。`studio_video_flow`先发布当前目标身份，再由`MpvCanvas.enter_audio_only_source`退役旧加载，复用原有PCM引擎及PlaybackClock；源时间经clip映射到工程时间，仍验证本代次PCM及缓冲，旧观测、无数据、未就绪播放和用户取消seek等待均不能越过门禁。视频仍沿原解码路线。

`recognition_preview`只持有本次临时cue的瞬态回执。零条final和失败不能删除原字幕；临时缓存ID不授予修改已有cue的权利。撤下临时候选前同时比较cue与译文，用户改过的内容保留。保存阶段与范围写回也拒绝零结果覆盖。[计划与实际验证](../exec-plans/completed/2026-11-02-moss-empty-recovery.md)。
<!-- moss-empty-recovery-20261102:end -->

<!-- long-media-cache-20261101:start -->
## 2026-11-01：可回收缓存使用后台资源预算（候选）

共享RuntimeCache与裁剪LIVE图层缓存读取`task_resources`已经发布的可用内存/前台状态快照，分别使用可回收池一半和四分之一；默认池至多1GiB、LIVE最多64项，显式自建缓存保持调用者预算。准入worker更新系统/进程树采样，GUI缓存访问不枚举进程。预算缩小时在下一次访问/写入按LRU回收可重建数据，固定项和编辑不受影响；内容身份、DPR和像素一致性不变。不代替前轮减少全工程扫描、快照和主线程工作的修订。[识别资源与证据](recognition.md#2026-11-01长素材按就绪分片推进候选)。
<!-- long-media-cache-20261101:end -->

<!-- bilingual-completed-daily-20261101:start -->
2026-11-01：原译文工具已合入长工程局部快照/QC优化及绑定浮窗编辑器。生成译文的BatchReplaceTextCommand必须声明PROJECT_METADATA，保证render.generation_metadata、QC和持久化不复用旧译文；原文局部编辑仍可复用未变译文/字词档案。独立导入轨道继续由自身cue编辑。一次批量一次事务/撤销，不逐条保存。[合流决策与验收](../exec-plans/completed/2026-11-01-bilingual-completed-daily.md)。
<!-- bilingual-completed-daily-20261101:end -->

<!-- editor-export-integrity-20261101:start -->
R2：列表文字由绑定浮窗唯一编辑，模型不授予原生ItemIsEditable、View为NoEditTriggers；双击信号仍开浮窗，避免缺失EditRole的空QLineEdit在保存事件循环中写回。取消先退役身份再清理，不回填旧值/全局撤销。旧清空使用既有original_text与版本化审核只读守门，隐藏、范围外和仅译文保持；不增工程字段。静态逐项alpha检查、内存一次裁剪、真实任务进度及本地失败/相邻快照继续保留。[最终R2决定和验证](../exec-plans/completed/2026-11-01-caption-doubleclick-integrity-r2.md)。
<!-- editor-export-integrity-20261101:end -->

<!-- bilingual-text-20261101:start -->
2026-11-01：AI 词库校对主页面与工作台搜索替换共用 `studio/subtitle_text_targets.py` 和 `text_target_widgets.py`，明确对象、语言/轨道及实际文本快照。生成译文仍从 `subtitle_translation.translation_records` 读取并派生 `translations`；导入译文仍是自身轨道上的 `StudioCue`，无可靠关联时不推测原文。`glossary/translation_review.py` 处理目标语言请求与已确认别名，原中文识别校对保留既有证据门。`BatchReplaceTextCommand` 的批量译文参数通过 `manual_batch_state` 一次更新记录、历史和渲染视图；原文与译文一起修改仍是一条撤销。`text_preview_list.py` 用模型重置更新匹配结果，避免逐行通知和大量 Qt 项销毁。[决策](../adr/2026-11-01-bilingual-text-targets.md) · [实施与验证](../exec-plans/completed/2026-11-01-bilingual-proofread-replace.md)。
`CueTableModel` 与 `CueReadingDelegate` 按当前语言层显示/查找正文，`studio_translation_edit.sync_editor_layer` 同步列表；译文编辑信号与原文分开，`StudioCueController.table_selection_changed` 保留当前层。独立导入轨道仍通过自身 cue 的编辑命令，生成译文通过 record 命令；界面显示和写入不会分属不同层。
<!-- bilingual-text-20261101:end -->

<!-- mcp-production-20261101:start -->
## 2026-11-01：独立 MCP 制作与采用检查

`local_mcp/production*.py` 按有限操作分派新建/打开/保存、识别、文字预览/采用、停顿和成片导出，仍复用原生控制器、服务与可撤销命令。新增 13 工具按现有开关/范围/权限直接执行；原 18 工具与批准计划保留，不新增逐功能授权或任务令牌。异步 job 绑定工程身份、revision、路径和内容，取消/撤权阻止迟到结果采用。

工程内容快照不证明磁盘媒体未变化：停顿采用前重新捕获原生音频输入指纹，对比音频图和来源 size/mtime。缺失、变化或缺少原始指纹即拒绝，命令及撤销栈不变。口吃整理的关联词库在读取和采用前各检查权限；识别使用保存的关联/全局词库时也检查，撤权取消相关在途任务。显式数据根才隔离 GUI Qt 设置，默认启动位置不变。[接口](../mcp-production.md) · [架构决定](../adr/2026-11-01-independent-mcp-production.md)。
<!-- mcp-production-20261101:end -->

<!-- studio-reliability-20261101:start -->
## 2026-11-01：编辑字段身份与短动效交付

字幕编辑的权威输入是当前工程中的稳定实体及原/译字段，不再依据视图缓存对象或开框时的说话人判定无需修改/目标失效。会话代次和暂态实体令牌保护切工程、拆分/合并/删除；撤销和失败回滚恢复身份。同字段冲突保留草稿并显示当前文本，复制草稿后才重新载入；重试写盘保持重绑后的同一目标。日志只留长度/摘要与异常帧链，版本沿诊断会话信息关联。

场景就绪交付有界、受代次/修订/活跃集合守门；静态与动效字形沿用既有缓存，近未来准备与当前工作分开。很短的整句动效可预备媒体帧，未来采样只入缓存，真正时间到达才发布。暂停仍计算当前几何；更早采样不得覆盖同一播放代次已发布的新采样。约束、容量与撤销语义见[本轮决定](../adr/2026-11-01-caption-session-and-delivery.md)，运行与最终产物见[执行计划](../exec-plans/completed/2026-11-01-studio-reliability-daily.md)。

起播时，PCM缓冲达到门槛还需等待上一条暂停音频控制请求的回执，避免视频先恢复、音频恢复继续排队。守门沿用现有单个在途请求，不新增时钟或重启；持续播放、无声音和不支持的设备不等待。
<!-- studio-reliability-20261101:end -->

<!-- daily-completed-candidates-20261101:start -->
2026-11-01：播放器恢复、手势收口/选框退役、双语Alpha8统计/动效预热/长重叠索引及特殊路径导出，已合流为79ad9b84日常。单一PlaybackClock、当前实例/媒体证据和关闭回调守门保留；暂停会补齐延后几何，预热线程/缓存有界且过期结果丢弃。半开区间/重叠顺序保持。具体设计仍见各原候选计划；高速、长尾和长稳没有宣称全部解决。[最终包验证](../../releases/daily-completed-candidates-20261101/README.zh-CN.md)。
<!-- daily-completed-candidates-20261101:end -->

<!-- player-transport-recovery-20261101:start -->
## 2026-11-01：播放器断连、重建与当前媒体证据

`playback/studio_mpv.py` 的 actor 独占读取 IPC，区分 request_id 回复和异步事件；连接失败关闭流并清空观测，三次连续传输失败或四秒后停止创建客户端。连接握手/属性订阅与 desired-state 恢复共享 deadline。有效的 property-unavailable 回复仍更新通信健康，不因暂停时间不动判死。新媒体代次撤销旧排队命令、字幕路径、desired state 和 seek/frame 缓存。

`studio_video_canvas.py` 把暂停和 loadfile-with-start 作为有序异步工作提交。一个后台恢复任务关闭保存的自有子进程，再建立独立 pipe/实例；GUI 经 queued signal 重新绑定 HWND 和当前工程。每次故障最多两次重建/十五秒，真实当前帧恢复后才给下一故障新预算。`studio_readiness.py` 复用已有恢复任务，重试开始清除旧失败；关闭期间 `studio_project_flow.py`、播放/多轨回调停止重新启动 follower。没有第二个播放时钟。

`native_video_region.py` 在向外部 mpv HWND 转交 region 前做 50ms 上限的 WM_NULL 响应检查。窗口失去响应时不进入会等待窗口线程的 SetWindowRgn，不分配/转交 HRGN，保留遮挡及有界恢复的机会。

READY 与首帧日志必须通过 `frame_readiness.video_frame_witness`：实例、连接、媒体、ACK/代次和当前路径都吻合；重新打开同一路径也要新证据。短暂断连后可用该媒体已证明的当前位置作重新核验目标，仍重新查询 VO 帧和位置；首次加载目标不放宽。`MPV_LOAD_REQUEST_QUEUED` 仅表示请求进入流程，不能称已载入。

恢复阶段和错误类别沿用现有状态/加载界面；加载失败有重试和返回，媒体读取失败与传输失败分开。原生日志按实例保留，包内日志只记录类别计数，命令名、request_id、实例/连接/媒体代次与重建结果可诊断而不暴露路径或字幕正文。[边界决定](../adr/2026-11-01-bounded-player-recovery.md) · [实际验证](../exec-plans/completed/2026-11-01-player-transport-recovery.md)。
<!-- player-transport-recovery-20261101:end -->

<!-- special-character-export-20261101:start -->
## 2026-11-01：特殊文件名与大量静态字幕导出（源码，未打包）

视频和音频仍通过无 shell 的独立参数传入，保留原 Unicode 路径。进入 `ass=filename`、`fontsdir` 或文件图 `movie=filename` 的路径值由 `exports/ffmpeg_paths.py` 先转义滤镜选项层，再转义滤镜图层；原生 `studio_render._filter_path` 与高级 `_ffmpeg_filter_path` 共用这一实现。单引号内的反斜线不能保护 FFmpeg 单引号，不能再用包裹引号加一次替换处理。

`static_caption_export._run_static_command` 在预览分支追加之后，将本任务目录下的 PNG 输入转换为 `captions.ffgraph` 中的 `movie` 源，使用相对文件名和单个解码线程；保持外部素材的绝对路径，重映射输入流索引和直接映射。图片数量不再增加进程命令长度。滤镜图继续通过 `-/filter_complex` 加载，仍走原有流式进程所有权、取消、预览、校验后发布与诊断保存路径；字幕时域、透明合成及音频图不变。

1736 条、附件完整特殊 basename 的生产任务命令为 819 个 UTF-16 单元，完整解码 360 帧并检查字幕像素及素材字节；直接图/预览另有 179 条任务。原生、静态、直接静态和混合字幕八个标点/Unicode 路径案例均有真实音视频解码。没有原用户长片或新 EXE，证据和具体回归见[计划](../exec-plans/completed/2026-11-01-special-character-export.md)。
<!-- special-character-export-20261101:end -->

<!-- style-font-daily-20261031:start -->
2026-10-31本地日常bbd/7dc：`font_picker_preview`默认展示「示例ABC123」，目标面支持中文时用同一RawFont；缺中文时显式UI前缀加真实目标拉丁段，状态记录`target_sample`和`sample_uses_ui_prefix`，控件/列表提示说明。`CompactLayerComboBox`按当前文字宽+56计入左右/箭头空间，B/I/U在字号/字距下的独立字形行，用32px以上固定QSS尺寸和8px间距，避免主题最小/最大值把按钮压成内容宽。预设仍可伸缩、数量说明在下，查询与提交边界及96面有界缓存保持。[实际包与边界](../../releases/daily-style-font-20261031/README.zh-CN.md)。
<!-- style-font-daily-20261031:end -->

<!-- studio-range-surface-20261031:start -->
## 2026-10-31：窗口边框派发、识别弹窗测量及缩略图需求归属（本机日常）

MainWindow.nativeEvent将WM_NCPAINT/WM_NCACTIVATE与已有NCCALCSIZE/GETMINMAXINFO一起交给客户区边框处理器。保留既有native handle销毁守门、窗口缩放/拖动/Snap与退出先隐藏后释放顺序，不增加重画循环或Enter拦截。可见Windows对照和未验范围见[计划](../exec-plans/active/2026-10-31-studio-range-speakers-window-surface.md)。

DialogSurface独占圆角背景；关闭矩形自动palette填充，Header/Body/Footer仅保留透明子层和必要分隔线。RecognitionCardHeader依据实际子控件的完整样式框测量高度；样式/字体/尺寸/布局变化即时更新，防重入并有事件批次末重测，不再分别缩放派生高度。方案保留字号及完整名称提示，展开视图继续独立popup。

时间轴已有基础片段和缩略图分绘保持。工程切换立即发布空需求，使排队旧结果在新画面首次paint前失效；需求owner包含工程实例/id及轨道/片段，源身份缓存仍可复用。真实首尾、圆角和命中几何不依赖图像就绪。原视频透明瞬态未复现，没有用此守门或正常截图宣称原因已查清。

上述实现已进入d5d9edbb/a4f76b10日常。实际桌面复核改用单次整窗复制，保留可疑帧的同次完整图；输入归属和Win32/DWM尺寸可能领先最大化动画画面，不能把动画外背景当客户区白边。WM_ERASEBKGND填色试验已撤下，最终没有新增背景补丁或重画循环。[同包、原入口与逐帧证据](../../releases/daily-studio-surface-20261031/README.zh-CN.md)。
<!-- studio-range-surface-20261031:end -->

<!-- font-picker-20261031:start -->
2026-10-31源码候选：字体选择器沿用字幕`font_metadata.resolve_local_face`身份，`font_picker_preview.py`以实际file/index/weight/style的RawFont画名称和示例。Windows已注册字体先校验name/head表与粗细，离屏直接文件/内存集合；实际非零glyph索引决定覆盖，缺字名称单独用UI字体，示例不能静默回退。`studio_font_combo.py`只为当前与可见行准备，单个GUI计时器约8ms/最多4面一批，96面有界缓存，隐藏/搜索清队列。查询和`committed_family`分开，控制器只从`fontPicked`正式提交；数值草稿读取已提交字体。预设独立自然宽度标签、5px间距、小修改状态点，数量说明在预设/语言层下方。[边界与原因](../adr/2026-10-31-font-picker-glyphs-and-commit-boundary.md) · [实窗与响应](../../releases/source-style-bilingual-motion-20261031/README.zh-CN.md)。
<!-- font-picker-20261031:end -->

<!-- style-bilingual-motion-20261031:start -->
## 2026-10-31：自动双语组、有效配方与仿射动效栅格

本轮为源码候选，未换日常。自动组保留cue组锚点，`language_layers`只持有独立外观、字号与缩放；`layout_layer`在字形测量前应用这些字段，`group_positions`依据两层实际换行/墨迹/外缘排列。能放入画面的无显式位置组只作最小视口修正；明确组/层坐标继续受作者控制，字号编辑不会回默认。呼吸在准备时预留最大宽度和间距，不逐帧重排。旧绝对坐标不猜测迁移，菜单「恢复双语自动排列」明确取消独立层位置/锚点，保留组位姿与外观，单次撤销。

`scoped_preset`按原生外观字段集识别完整旧预设，缺少后加字体面字段仍按默认补齐；完整预设替换配方，稀疏patch继承未声明项，几何开关只携带声明的几何。`effective_layer_recipe`与渲染器同样物化有效外观，检查器不再直接把旧配方当画面值；整组混合状态比较两种语言。预设独立窗口退役，收藏、导入/导出、隐藏/恢复和AI删除仍在现有预设管理。

`uniform_line_unit`仅识别完整文本单元的呼吸/漂浮/摇曳/摆动。场景worker按原时钟对静态文字、描边、阴影图层合成仿射变换；逐词、逐字、模糊和作者构造继续原路径。场景64MiB、字块32MiB预算和关闭释放保持不变。高级导出从已解析字体面取得独立TTF/OTF字节，临时props每个字体面只一份，浏览器先等字体；32MiB文件身份缓存不进入工程schema，TTC/OTC仍走系统字体。

复杂半透明描边首次布尔差集、GUI长尾和Qt/Chromium边缘差异仍保留。布局、导出与生命周期的实际证据见[源码交付](../../releases/source-style-bilingual-motion-20261031/README.zh-CN.md)和[决定](../adr/2026-10-31-automatic-bilingual-layout-and-font-truth.md)。
<!-- style-bilingual-motion-20261031:end -->

<!-- editor-bilingual-20261031:start -->
## 2026-10-31：候选、双语默认项与动态浮窗高度

候选阅读顺序与正文组成A/D环，W进入/上一行，不再使用Shift+S；无候选时A/D保留光标。Shift+1/2/3只处理当前绑定草稿中光标命中或单字选中的代词，吉他/其他等排除；只在确认时通过原单次撤销事务写入。通用E默认暂停和译文优先，缺译文回原文；显式画布/层入口仍绑定其持久对象，不把文本默认项扩张成样式层切换。偏好使用既有Studio偏好袋两个可选键，不改工程格式。

候选区根据真实行高度预算；新行在测量前纳入布局。CaptionShortcutHint沿用WrapLayout，以独立QLabel保持完整快捷键组；Shift+Enter先于Enter/Shift+R，提示占完整行，动作按钮另行。CaptionEditorWindow使用totalHeightForWidth，面板竖向Preferred允许随内容增长；旧Fixed把需236的面板限制为210，导致候选底96与正文y84重叠，现正文y101。增长向上，底边仍锚定首字幕轨上方8像素，不改变视频容器。

无目标时清空、隐藏语言徽章并禁用编辑。旧列表hydrate在_following期间不能填回前一条原文；当前有目标时标题/语言/正文来自同一CaptionEditTarget。保存失败保留草稿及身份，成功关闭规则保持。[完整交付及边界](../../releases/daily-editor-bilingual-20261031/README.zh-CN.md)。
<!-- editor-bilingual-20261031:end -->

<!-- home-timeline-float-20261031:start -->
## 2026-10-31：底部非模态字幕窗与正式保存的归属（已入日常）

CaptionEditorWindow独立于主布局，默认水平居中于视频区，下沿固定在首字幕轨道上方8逻辑像素；候选/参考/错误增长向上覆盖，不挤压视频或重建播放器。可见与输入锁定分开，时钟只在稳定目标改变时重绑；正文/光标/组合输入/候选即锁定原工程、cue、轨道、语言层。确认、外点和普通关闭均在保存成功后收起，不吞外部鼠标事件；关闭后不自动重新跟随显示。

Ctrl+S由正文显式分派。正式保存以命令返回结果判定，不以浮窗是否可见判定；提交内存后用会话令牌保留同一目标到磁盘结果，成功结束会话并关闭，失败保留全文、原对象和dirty供重试。工程/世代/草稿对象变化时旧结果不接管新窗。既有异步自动保存和格式保持。媒体只保留media_clip_shape单一裁切，结合空轨画布/网格和暂停视口守门；[决定](../adr/2026-10-31-caption-editor-nonmodal-follow.md) · [实包与原入口](../../releases/daily-floating-editor-20261031/README.zh-CN.md)。
<!-- home-timeline-float-20261031:end -->

<!-- editor-runtime-tail-20261030:start -->
## 2026-10-30：候选中的草稿与片尾边界

实现位于[固定源码](../../archive/source-relocation-cleanup-20261116/README.md)，共享根源码没有覆盖。E/轨道/译文在IME确认和实际文字核对之后才结束草稿；保存错误记录内存/磁盘及快照/写入阶段，保留dirty和可重试内容。批量改字与单条使用一致的对齐待更新标记，原证据保留。

media_clip_geometry提供素材底色/缩略图/波形/边框的共同真实形状，有界overscan不把视口边缘画成片尾；空轨画布和网格独立。TimelineFeedbackMixin统一手动/滚动条/跟随上限，小量输入按幅度映射，暂停手动视口不被旧播放头观察抢回。没有改源映射、速度或导出范围。实包、151项和未复现的原始保存差异见[交付](../../releases/candidate-editor-runtime-tail-20261030/README.zh-CN.md)。
<!-- editor-runtime-tail-20261030:end -->

<!-- caption-editor-a-20261030:start -->
## 2026-10-30：A字幕编辑器的布局和键盘上下文

`studio/caption_editor_panel.py` 的 `CaptionEditorPanel` 只负责常规Qt控件、文本层级与候选导航；`studio_workspace` 将其放在 `subtitle_edit_dock`，作为 `video_overlay_host` 下方独立布局行，不再加入原生视频同格。显示/隐藏由dock拥有，主画面几何随布局正常变化，不手工清除GDI视频矩形。正文18px半粗体/左对齐、独立主题输入色，按内容有界增高及滚动。

`caption_editor.CaptionEditorMixin` 继续拥有绑定草稿、工程/字幕/轨道/语言身份和确认事务，不引入工程或设置schema。正文Shift+A/D调用Qt字符光标移动并按方向收拢选区；正文Shift+R等同Enter确认。`CaptionSuggestionView` 获取焦点后，Shift+W/A/S/D按行列导航，Shift+R仅暂存当前单处候选，末行Shift+S返回正文；已处理行保留导航位置，不自动选下一处。裸字母仍交给文本输入，ShortcutOverride阻止外层审核导航抢占。Shift+R在输入法组词时先按Enter同样的IME守门处理。

同条原文只在关联译文按需展开，导入字幕不伪造关联；没有前后句面板或确认结果页。失败保留草稿，以中文说明和折叠技术细节呈现。主题回调遵守全局ThemeRootFilter的无参 `refresh_theme_palette()` 契约，可选显式theme仅供调用方复用。所有候选显示历史均为运行态，不写用户数据契约。

产品源码和正常入口/冻结证据见[本轮计划](../exec-plans/completed/2026-10-30-caption-editor-a-docked.md)及[交付](../../releases/daily-caption-editor-a-20261030/README.zh-CN.md)。
<!-- caption-editor-a-20261030:end -->


<!-- studio-performance-20261030:start -->
## 2026-10-30：按字段提交与私有计划接管

`PaintPatchCommand`只记录受影响字幕的不可变叶值，写时复制可变祖先映射，原/译文独立；纯颜色不做几何规划。已有纯色填充省去冗余配方，渐变替换、字号、描边宽度、预设及缩放继续按真实依赖处理。

大动作保持每页一个运行/一个最新请求，取消检查进入规划循环。未发布不同字段与后续几何叠加，拖动期间保留预览；GUI核对实例/路径/版本/层/目标后接管worker私有before/after，单次原子事务发布，保存等候最后有效动作。可信全局几何命令声明studio_state快照键；普通嵌套元数据命令升级完整快照，回滚恢复最早值。

混合样式按presentation revision缓存；语言恢复按源内容/时间/语言/报告身份失效，活的接受决定仍及时重查。原样式提交跳过重复检查器读入，列表摘要只因其依赖变更刷新。现有纯位置等价数学和持久数据契约保留，所有样式映射保持可安全修改的独立所有权。[实测与限制](../../releases/daily-studio-performance-20261030/README.zh-CN.md)。
<!-- studio-performance-20261030:end -->

<!-- timeline-operations-20261030:start -->
## 2026-10-30：剃刀、修剪与I/O采用同一项目时间映射（已入日常）

`studio/timeline_feedback` 在已有静态轨道缓存之上绘制媒体剃刀、真实剪口、边缘手柄和I/O。媒体预览保存目标、源帧、吸附与锁定信息，点击使用同一时间；只有实际链接且可编辑的音视频联动，独立音频使用单轨分割命令。`timeline/media_edit_time` 依据目标素材自己的有理帧率换算，不借用导出帧率。悬停/范围拖动不写工程，范围松手共用原set_range事务。

修剪预览只持有媒体图几何，完整验证和字幕快照留到提交；手势期间合并可选缩略图质量刷新。真实边缘用时间映射命中10逻辑像素，最近端点优先；光标自动滚动按像素速度有界，素材到头停止。绘图坐标有界但不为视口边缘画假片尾。尾部32–180逻辑像素余量只增加可滚动画布，不增加工程或导出时长。

Fit明确触发，手动比例不被普通选择/刷新重置，resize保留每秒像素。`studio_state.timeline_view` 保存initial/manual/fit和可见毫秒，兼容zoom/scroll，保存比例改读剪后工程时长。拖动与释放后的预览重新定位不会立即抢走视口。[所有权决定](../adr/2026-10-30-timeline-edit-feedback.md) · [实测及交付进展](../exec-plans/completed/2026-10-30-timeline-operations.md)。
<!-- timeline-operations-20261030:end -->

<!-- proofread-retention-20261030:start -->
## 2026-10-30：修改后留存复核行，隐藏工作台合并发布

`glossary/proofread_retention`在既有studio_state中记录本轮、稳定cue/原文层、正文散列、提议ID/跨度及留存/忽略。采用幂等，手改和批替换不移行；只有主动忽略行/所选/当前列表结束留存，且保留已改文字。纯忽略不计已修改；未处理处数、采用处数及留存行数分开。新轮次只能由明确校对按钮开始，局部重匹配不会复活忽略，撤销/保存重开共用命令内记录。

单行更新复用库快照和有界不可变规则；一般手改按上下文/等值块重定位，重复片段归属不确定时失效，显式采用按已校验跨度精确移动其余字符位置。隐藏Studio立即更新规范数据和保存DTO，按工程实例/世代合并通知，返回一次发布最新渲染和面板；保存不读旧DTO。纯保存域不触发渲染，独立字幕复用增量DTO，字幕收据可回读的不可变blob减少GUI递归冻结。隐藏页或借给导出页的画布不做定时字幕预热。

R在过滤/异步QC之前捕获活动项、语言层和工程世代；多选取活动项，无明确选择则按播放头、当前字幕轨道及最近区间定位。筛选外当前项临时显示而不伪造待办，主动前进后锚点随当前项移动。初始化恢复的首行不算明确用户选择。

导出快照经`projects/project_snapshot`只复制持久字段，未提交事务拒绝捕获，入页前排空最后样式动作；控件恢复只生成一次摘要，归还后不再从worker进入旧Qt发射器。校对私有保存以真实QThread.finished收口，限时排空仍处理GUI事件。[语义与所有权决定](../adr/2026-10-30-proofread-retention-and-hidden-publication.md) · [测试、崩溃证据及剩余边界](../exec-plans/completed/2026-10-30-studio-proofread-retention-stability.md)。
<!-- proofread-retention-20261030:end -->

## 2026-10-30：结束页 B 版、批量替换和时间轴工具栏进入日常

完成页由 `app/completion_todo.py` 展示52px操作栏；全部类别用主题菜单，经 `completion_review.open_review_row` 定位字幕或说话人管理，语言待恢复沿用当前任务工程路径的统一Studio入口。信息摘要默认展开且宽窗等高，只有新一轮完成才重置；`CompletionContent` 用独立的六行最小高度分配视口剩余空间给预览，短窗保持滚动。

首页入口在卡片标题右侧；批量替换一行对应一条字幕，并展开回原 `TextOccurrence` 应用链；工具栏按 editing/view/display/output 形成四个胶囊，`timeline_zoom_slider` 通过 `view_changed` 跟随可见长度，使用对数缩放。数据契约、替换业务与现有撤销路径保持，最新C91源语言边界不回退。[实际日常与验收](../../releases/daily-ui-completion-20261030/README.zh-CN.md)。

<!-- studio-interaction-20261030:start -->
## 2026-10-30：明确动作与有界样式准备（源码）

`StyleApplication`绑定工程实例、持久cue和语言层，只持有主动预设副本及增量字段。读取、选择镜像与范围动作分开，`capture_scope`解析稳定合并归属、锁定和缺译，数量与写入一致。套预设开关只控制保存的变换字段；所有色块在阻塞读入后显式回显，混合颜色有可见状态。

128条以上使用驻留worker、不可变呈现输入和每页一个运行/一个最新请求，GUI核对工程/路径/视觉/映射/目标后一次提交。保存等待，切工程取消，完整绝对坐标只在等价条件下复用。编辑卡统一子控件按键和鼠标退出，预编辑及同轮候选确认键不传播成字幕提交；错误保留取消。Shift+1/2/3负责当前代词，Shift+R保存并关闭。[所有权与边界](../adr/2026-10-30-explicit-style-actions-and-preparation.md)。
<!-- studio-interaction-20261030:end -->

<!-- review-editor-20261030:start -->
## 2026-10-30：统一当前问题与绑定的分层草稿（已入日常）

`subtitle_rules/current_issues`从原始QC、当前文字/时间、语言层和处理决定投影当前有效问题。列表、详情、筛选和审核共用稳定字幕/轨道身份，关联译文按组最高严重度计一次，独立导入不按时间强并。诊断和可选提示保留；入场队列冻结有序ID和分母，剩余随决定/撤销更新，只有主动选择全部才审核全工程。旧来源邻句只是上下文；另一时钟的对齐词尾不能裁掉精确全文来源的原生末字。

`CaptionEditTarget`绑定工程实例、持久项/轨道、存储层、角色和语言。最后明确选择独立于残留列表/表单；播放头和迟到结果不能改绑定。原/译/独立导入共用浮动框，具体候选、忽略、定点代称只改草稿；Enter把目标文字与相关跨度决定合为一次撤销，Esc取消。译文命令只保存目标记录，其他完成结果保留。Qt UTF-16光标与Python Unicode跨度显式转换，裸P正常输入，Shift+1/2/3定向替换单代词，Shift+R保存并关闭。

运行缓存用稳定空身份避免列表绘制反复投影全工程；不可复制的全局空标记不放进工程缓存图，保留导出deepcopy兼容。严格等价的位置规划跳过测字/全量快照；大目标先显示进度再一次发布，其他锚点/组变换/缩放/旋转仍用原测量及后台准备。QC归属于页/请求，Windows Job管理其子进程；关闭撤销请求并拒绝迟到结果，不能按进程名清理。[事务约定](../adr/2026-10-30-current-issues-and-layer-edit-transactions.md) · [实际验收及边界](../../releases/daily-review-editor-20261030/README.zh-CN.md)。
<!-- review-editor-20261030:end -->

## 2026-10-30：保留完整工程，优先准备当前双语画面

本轮以5bba5354性能日常合流，沿用其 `PlaybackCaptionCache._window_revision`、窗口索引/退役锁、字体缓存和批量变换准备，不再并存另一套窗口物化策略。完整原文、译文、说话人及时间索引仍由不可变 revision 持有；首显只物化请求窗口，姓名邻接布局保留既有全量路径。后台工程 reader 先做文件可读性检查，解码探测继续异步，避免冷启动探测进程挡住数据提交。Qt model/控件仍由GUI线程提交，旧加载代次和切工程结果继续拒绝。

同1392条含译文工程在29.591秒验证原文/译文、列表、时间轴、真实选择/编辑/撤销及快速退出重入。最初b18源码可操作首显约15秒；最新性能日常已先降到约5秒。本轮合流前后最新底4.82/5.02秒，热重入0.71/0.90秒，不声称本轮又缩短整段首显；冷首轮1秒目标未达，约2秒工程/页面准备与首次播放器、字形准备仍占主要时间。保存失败的实窗恢复保持全部双语内容。[测量口径与限制](../exec-plans/completed/2026-10-29-multilingual-text-fidelity-and-recovery.md)。

<!-- italian-long-performance-20261030:start -->

<!-- italian-long-performance-20261030:start -->
## 2026-10-30：长工程预览窗口与批量呈现

当前日常的不可变RenderRevision仍保留完整工程，PlaybackCaptionCache只物化所请求的原文及译文伙伴；窗口索引与退役共用gate，姓名邻接布局沿用全量路径。隐藏大范围变换表单延迟到显示，常见外缘原文锚点使用等价几何公式；FreeType face每线程最多4个，不共享可变字体对象。原有布局/栅格缓存边界保留。

scoped_transform.transform_plan是纯准备函数，StudioRevisionStore.authoring_render提供持久cue ID，避免独立字幕空source-ASS和剪辑投影误用。大范围UI变换由裁剪的不可变呈现载荷送既有驻留进程，进度首Paint后开工，手势最后预览保留；结果经工程/路径/视觉/映射版本守门，使用原命令一次undo。线程等待与失败回退不读取QWidget。[所有权决定](../adr/2026-10-30-caption-window-and-bulk-presentation-preparation.md)。
<!-- italian-long-performance-20261030:end -->

## 2026-10-30：说话人原子角色提交与校对私有保存

说话人管理按稳定label排队，退出当前输入派发后停止试听并一次提交归属字段；不再用完整工程序列化实现角色变更。撤销持有所属cue/说话人与恢复元数据，重复点击幂等，关闭/切工程/声纹晚回调核对对象所有权。低占比策略在最终声纹合并后同时判断≤3条、≤0.5%、≤10秒，手动恢复/分类/撤销自动决定保留；已忽略列表可恢复。沿用忽略对预览/导出/压制的排除语义，原cue在恢复缓存中保留。

校对页返回复用规范工程，先捕获私有持久化字段再由写线程物化/校验/原子备份保存；无法marshal的旧Mapping兼容深拷贝。大型JSON分段编码，保存确认前明确显示保存中并禁止依赖最新磁盘的动作。词覆盖撤销只持有编辑cue，渲染快照复用未变覆盖行的不可变blob，比较内容字节以发现原地修改。识别PCM试听仅在素材版本/音轨和简单单层图形完全匹配时只读切片，其余走原精确图形。实测返回约0.824秒、最长间隔约1.10秒，仍不是100–200ms全达标。[证据](../reports/archive/2026-10-30-review-speaker-multilingual-repair.md)。

## 2026-10-30：字幕导入的来源、语言与轨道身份

本节SRT实现已合流至9cd53f15日常，候选两主题各28项、原入口28项和真实字幕/工程往返通过；完整交付见[日常说明](../../releases/daily-srt-import-20261030/README.zh-CN.md)。

`projects/subtitle_import` 先读取全部字幕文件、校验 companion/旧JSON/Actor/严格文件名尾字段，生成独立来源、UUID轨道和UUID cue；不扫描或删除台词里的标签。`timeline/subtitle_import_command` 一次提交新增内容和 generation_metadata.subtitle_imports，通知列表及时间轴各一次，支持撤销/重做和指定单轨替换。单文件、文件选择批量、桌面批量和拖拽均经 `StudioMediaFlowMixin._import_subtitle_files`；媒体/工程伴随拖拽在其准备完成后导入。保留原始工程时间及重叠，不以外部序号或显示名定位旧 cue。

轨道继续使用 StudioSpeaker.id；元数据单独保存来源说话人/语言，显示名可重复且可修改，timeline轨头两行显示说话人和语言。未知信息仍建立独立轨道。译文独立导入时沿用普通cue编辑链，只在可信导出association中保留关联，不强写translation_records或删除不等长的原文/译文。

`exports/subtitle_metadata` 为 Studio/完成页 SRT 写 `.srt.2byte.json`，`subtitle_rules/output` 在原识别输出事务内写同协议；校验实际字节和逐行时间。识别格式、工程schema均不变。旧合并SRT无身份信息时无法逆推出人物。[协议与边界](../adr/2026-10-30-subtitle-import-source-identities.md) · [实际验收](../exec-plans/completed/2026-10-29-srt-import-tracks.md)。

## 2026-10-29：三项修订进入日常

导出借用代次、GIF有界透明帧索引与时间映射已进入6a08796b日常。合流版保留较新的原生窗框和贴边治理，窗口位置消息只防止Qt二次扩大，不更改原生协议已确定的矩形；客户区与Qt×DPR仍严格校验。主工作区其他隔离源码另记；当前日常的固定来源与证据见[打包说明](packaging.md)和[日常交付](../../releases/daily-export-window-gif-20261029/README.zh-CN.md)。

## 2026-10-29：持续范围与语言层变换（已入范围恢复日常）

`presentation_scope` 为预设、样式库、属性和控制框共用入口，按稳定ID解析当前/已选/说话人/全部及锁定项；空目标明确提示。`scoped_preset` 处理是否携带几何和语言层覆盖优先级；`scoped_transform` 区分绝对数值、拖动位移与缩放倍率，保留双语组布局。`caption_transform_panel` 固定手势对象与版本，预览仅更新可见结果，结束一次提交、撤销/重做及缓存失效。几何和混合样式按一次操作复用，不再逐条重复字形布局。时间轴后台缩略图/波形重绘在画面字幕变换期间合并，直接交互更新照常执行。

源代码位于 `tmp/scope-retry-20261029/source`，基于最新日常的完整分层链并保留上一轮校对/时间轴增量，未覆盖共享工作区；完整候选已合流最新导出/窗口/GIF并换入本机日常18fdb087。[固定来源和回退](../../releases/daily-scope-stage-20261029/README.zh-CN.md)。实现、实窗与剩余性能边界见[本轮记录](../exec-plans/active/2026-10-29-scope-transform-and-stage-retry.md)和[所有权约定](../adr/2026-10-29-scope-and-stage-recovery.md)。

## 2026-10-29：导出借用、窗口客户区与 GIF 动画（源码）

导出仍借用 Studio 的同一 canvas。`StudioExportWorkspace.release_preview` 先撤销借用代次，再取消本次任务、暂停、恢复本次静音、断开导出页自己的观察信号并归还 canvas；重复调用无副作用。工作线程捕获自己的取消事件，进度/成功/失败/取消携代次回 GUI，已归还或过期的事件不再移动播放器。正常终态停止进度时钟、清待发布帧；构造失败也归还已借用的播放器。Studio 保留导出前的选中范围、片段选择、横向视口和纵滚；不修改轨道锁定、隐藏、静音或工程时间数据。

无边框 shell 的原生客户区必须与 QWidget 绘制矩形按 DPR 对齐。工作台可见时，`app/window_constraints.native_windowpos` 保留普通状态的原生尺寸请求；最大化用目标屏幕工作区、全屏用完整显示器范围，均用物理像素处理。窗口位置消息跳过会扩大 native 高度的默认处理，避免 Qt 已缩小、原生客户区仍更高而露出外围背景；Home 保留 Qt 原生尺寸协商，普通拖动/缩放仍由原来的命中测试与系统移动处理。根背景全域不透明绘制，外框不再使用圆角样式裁掉角落，内部卡片间距保留。主页三张识别卡片更新响应式档位时禁止同步重入，避免原生客户区恢复正确后，半更新的子卡片尺寸再次触发父级选档与递归重排。

GIF 入口与普通媒体共用后台 ingest、素材池、时间轴编辑与持久化，原文件仍是唯一素材来源。`media/animated_gif` 累计每帧原始时长，并把合成后的透明帧索引到可重建磁盘缓存；副轨进程和 `exports/export_media` 共享时间查找。只有工程时钟推进，片段延长时在有限长度内循环；长帧的有效区间也供播放就绪检查使用。详见 [GIF 时间与缓存决定](../adr/2026-10-29-animated-gif-frames-follow-project-clock.md)。实际证据与未验边界见[本轮计划](../exec-plans/completed/2026-10-29-export-recovery-window-gif.md)。

## 2026-10-29：校对日常合流验收

校对音频的QAudioSink和实际QBuffer由playback/audio_output_worker.py的独立事件循环持有，GUI发不可变PCM和短的同步控制命令；暂停/切换清队列与自然EOF排空分开，所有者销毁或初始化失败时停止线程。保留既有play_plan音轨试听接口。当前已随校对日常换入。[所有权决定](../adr/2026-10-29-proofread-audio-output-thread.md)。

## 2026-10-29：词库校对的试听与真实词库维护（源码）

本轮补充：`glossary/proofread_policy.py` 是口吃开关的共用有效性边界，覆盖 stutter、merge（疑似重复）及 AI/证据中实际删除重复片段的编辑；真实规范词纠错单独保留，不能按“原文有重字”过滤。已采用的正文不回滚，关闭不写采用/忽略决定。列表分组、可见标记、筛选统计、行选择和单条/批量应用均使用此边界。关闭时新的本地线程不计算重复检查，返回回调再次读取当前设置；重新开启只重新检查当前正文。行复选框始终绘制，不再有模式状态；正文拖选/双击编辑及独立按钮不触发行勾选。规范词主文本只用 canonical，条目对象及来源/别名仍留在 UserRole 与提示中。离页停止本地检查、匹配、定时器及延后启动的回调，保留授权的在途 AI；重入按原范围恢复。

时间轴播放头用 QPointF 保留亚像素位置，自动跟随每个 Clock 更新直接移动，不再等待整设备像素；Clock 频率未降低。静态绘制在单次 paint 内复用轨高/轨道几何，结束立即释放；缩略图格用 8MiB LRU 复用带 DPI、尺寸、渲染提示和实际图片身份的栅格，亚像素放置与平滑变换避免位图整逻辑像素跳动。晚到图片/refinement、尺寸/DPI 变化自然换键；波形、选择、样式、时序及媒体失效规则沿用原路径。验证命令、同工程数据与边界见[本轮计划](../exec-plans/completed/2026-10-29-proofread-controls-timeline.md)。

`playback/cue_audio_preview.py` 用当前工程的稳定cue ID取完整时间范围，经既有 audio_graph / resolve_audio_layers / compile_audio_mix 处理媒体、音轨、剪辑和连续时钟。默认前后留白为0。`playback/cue_player.py` 负责一个QAudioSink和后台解码；24MiB/32项PCM缓存指纹含工程、cue、范围、完整音频层和文件size/mtime，不用显示文字估计时间。新请求ID隔离旧回调，加载暂停只撤销播放意图；播放暂停/继续用suspend/resume，切换/离页用reset清队列。20ms轮询设备进度及错误，只同步状态；自然EOF让有限PCM队列排空，避免reset截尾。关键阶段及失败写proofread-preview诊断，正常错误在页内反馈。

`glossary/proposal_safety.py` 与 `proofread_rules.normalize_occurrence` 供本地候选、AI合并/入页和统一写法使用；保护正确词、语气词、正常常用词与数量语境，保留已确认完整别名和多字词错一字。`glossary/term_editing.py` 从当前不可变快照列出真实条目、别名及库身份，未确认AI记录不列为规范词；编辑内置数据使用现有hidden_reference_terms及用户mappings，单次原子写入。`term_editor.py` 区分别名修改和整个条目删除。变更重建索引、清除未采用的词库/一致性建议、取消旧任务，但保留确认正文；库级恢复只影响目标库，遇后续外部变更拒绝覆盖。

校对页的行选择以稳定cue ID保存，与文字选择/建议采用状态分开。当前搜索、状态、说话人、隐藏/锁定范围决定可处理ID，筛选变化剪除范围外选择。批量忽略用IgnoreProofreadRowsCommand一次AUTOSAVE域事务，保留正文/译文，决定按文字指纹持久化；批量采用先用proofread_batch校验原文区间及冲突，逆序替换，再沿用BatchReplaceTextCommand与译文source_sha状态。各自一次保存调度和列表更新，不逐行重建。来源详情分行展示词库或AI、原词、目标及规则。[验收与限制](../exec-plans/completed/2026-10-29-proofread-audio-lexicon-batch.md)。

## 2026-10-29：批量提交、翻译调度和定位确认（已进入性能日常）

性能增量已在045c716d日常固定底三方适配，进入d31019d6。实际原文/译文/整组检查面板经`scoped_style.style_patch_command`，在当前事务按style/base/speaker/appearance/transform/translation值复用原文材质；译文和独立图层保留原路径。旧字段入口同样采用字段增量与一次undo事务；`style_field_patch`只在当前事务按样式/基底/说话人/外观/有效几何复用物化，未知transform元数据各条独立保留。`StudioCueTableModel.refresh_cues`按连续行段通知，文字/时序筛选最多重建一次，纯样式不重建筛选；时间轴`invalidate_cues`一次清布局缓存/算轨道/刷区域。`StudioRevisionStore`只对纯样式域复用不可变studio_state，内容/时序/结构/元数据仍重新捕获；等值DTO外观只在当前捕获内共享。字幕集合移动复用原timing事务，AV结构编辑继续完整验证；预览区多选最终位置/大小一次提交，未改字段不复制主选。

`PreviewBinding`保留较新日常的复合evidence摘要、document/evidence memo和trust_rows行为，仍校验所有原dataclass字段及原规范JSON SHA，只用原生JSON编码dataclass替代预先asdict深复制；实际26MB工程和嵌套变更与旧指纹相同。没有把未提交预览或迟到结果直接写进工程。

字幕翻译顶层最多4个在途批次，线程各有facade、HTTP请求各有adapter回执；稳定ID合并，失败只重试失败项，取消保留完成项。网络AI不占本地CPU后台槽，broker4线程，播放/拖动仍一路。临时429保留诊断但不永久拒绝未来请求/误熔断，调用方继续有界退避。工作台和识别译文入口遵守既有开关与并发设置，不改用户契约。

暂停seek的已完成近邻帧确认仅接受当前世代的seek→playback-restart、非seeking和100ms范围内的实际时间；未确认仍40ms，旧代次/旧序号拒绝，丢事件兜底保留。[决定](../adr/2026-10-29-completed-seek-frame-acknowledgement.md) · [性能与未闭环项](../exec-plans/completed/2026-10-28-workbench-translation-performance.md)。

## 2026-10-28：有效选择、字段样式提交与滚轮方向

`StudioSession.selected_cue_id` 是主选，用于面板展示；批量目标经 `StudioCueController.selected_cue_ids` 从 `SelectionScope` 展开 ALL、ROW_RANGE 或显式 ID 集。新手动选择将样式范围切到“已选”，切换属性控件和模态颜色窗口不重新定义选择；明确点击“当前／说话人／全部”仍可改变之后的编辑范围。范围按钮不复制主选整份样式，明确选择完整预设继续沿用原预设应用流程。

列表点击会定位播放头；该时钟观察只更新 observed/playhead target，不覆盖用户保留的多选。当前字幕刷新按选择描述与行号判断，不能把压缩 ALL／ROW_RANGE 当成空的显式集合。取消选择会释放保留状态。次要角色组的成员仍由原 `select_speakers` 产生实际字幕 ID，折叠／展开不改变成员，锁轨继续排除。

`StudioStyleController` 保存控件显示基线并记录明确操作的字段；数值去抖草稿同时冻结本次目标 ID。字体、字号、填充、描边、阴影、对齐等公共路径向 `caption_style/style_field_patch.py` 提交字段增量，各 cue 保留自己的 base preset、未改 appearance override、transform、recipe 内容与动效。丰富阴影只合并本次字段，避免面板四舍五入或主选形状覆盖其他字幕。相同结果复用派生样式，本次无人引用的 scope 旧副本才清除。一个 `SetCuesPresentationCommand` 保存所有目标各自原值，一次撤销／重做。

时间轴滚轮依次读取 `angleDelta.y/x`、`pixelDelta.y/x` 的首个非零值，一次事件只处理一次，零事件直接接受。Windows Qt 的 Alt＋纵向滚轮实际走横轴；正值向早平移、负值向晚平移，仍为当前窗口的 12%。Ctrl 优先且仍以鼠标为锚点按 0.8／1.25 缩放；播放位置不随滚轮平移。相关源码与真实窗口证据见[验收计划](../exec-plans/completed/2026-10-28-editor-wheel-selection-style.md)。

## 2026-10-28：词库行级忽略、局部刷新和译文 SRT

- 校对页采用稳定 cue ID。忽略当前行尚未处理的提议是独立元数据命令，保存真实 `ignored`；正文、译文、时间和实际采纳次数不改变。记录关联正文 SHA 与建议词对/范围，可撤销、重做和保存重开；新建议不永久屏蔽。[决定](../adr/2026-10-28-proofread-row-decisions.md)。
- 单次操作只更新受影响行的布局、筛选成员及统计；“已修改”含已忽略行，文字已改和忽略条数分开。后台匹配按工程/任务/正文/单调 cue 版本丢弃迟到结果；初次全量匹配不因单行编辑反复重启，改过的行排队复查。局部口吃/证据检查可取消，统一写法仍使用全片上下文。
- 当前时间轴视图直接引用原 cue 对象时，文字/样式就地修改复用时间区间索引；派生投影、时序、结构和媒体改变仍重建。不能以跳过派生刷新换速度。
- 校对自动保存用私有快照和现有备份/原子写入流程。后台紧凑 JSON 与原有格式字段一致，仅空白不同；手动保存默认仍为缩进格式。后续保存去抖，不在上一份保存完成回调里立即抓取新大快照。离开/切工程/导出前排空最新保存，失败留在原页并说明。保存与检查向共享线程协调器申请交接间隔，隐藏页面会撤回自己的申请。
- 导出 UI 从翻译记录读取语言层，不依赖 legacy render cache 或父窗口是否已显示。同后缀的原文与译文用不同文件名（如 `字幕.zh.srt` / `字幕.translation.zh.srt`）；全缺译的译文层拒绝发布，部分缺译在回执和界面明确说明。空媒体路径回到工程 exports，不把当前进程目录当源视频旁边。原文、译文、双语均先真实写盘并独立解析再发布。

正常窗口和真实工程文件回读的证据见[本轮计划](../exec-plans/completed/2026-10-28-proofread-performance-and-translation-srt.md)，日常 EXE 尚未替换。

## 2026-10-27：译文选择、人工写入和短缝衔接

日常合流继续使用既有 `CaptionTextTools` 和原文/译文/整组样式选择器；补译草稿提交时保留并重映射局部标记，带格式的粘贴先提交目的地文字，再应用标记，一步撤销。原生 Windows 快捷键与 Qt 事件先经过同一译文层路由，避免 Ctrl+V 被链接快贴抢走。重叠优先目标必须同时是当前选中、显式关联且仍在选择范围内，取消选择后的旧 ID 不参与命中。

`WaveformTimeline` 的译文命中按原文半开区间，不要求已经有渲染文字；活动字幕层、译文 ID 集、目标语言与明确关联共同决定命令目标。重叠候选不唯一时选择关联；真正空白的位置不复用旧选中。`studio_translation_edit` 统一文本剪贴板和绑定草稿，右键继续携带层信息，原文“添加/编辑译文”和译文层的添加/E 入口通向同一编辑器。普通文本及 MIME 同时提供，MIME 不包含可被误用于目的地的源 cue ID；多选不隐式批量粘贴。

手动提交经 `StudioCueController.set_translation → studio_bilingual.set_manual_translation → subtitle_translation.set_manual → ApplyTranslationSnapshotCommand`；正式记录与渲染视图一起撤销和保存。面板输入只改草稿，提交才更新工程。请求冻结工程身份、源文/区间/说话人、目标语言、记录及会话修订，迟到成功和错误统一丢弃；撤销不倒退会话修订。人工采用相同候选仍转换状态，清空记录继续保护，旧字典迁移的生成时间不被误判为用户编辑。见[选择和保存约定](../adr/2026-10-27-manual-translation-targets.md)。

`short_gap_bridges` 是识别与工作台的共同显示算法：前句结束最多延长 500ms，句首、词时间及真实重叠保持。阅读时长上限不再否决这次显示衔接；英语/韩语/欧洲语言在末尾裁切后也重锁，中文/日文保留既有末尾重锁。既有工程仍通过 `BridgeShortGapsCommand` 显式修复，一步撤销；译文沿同 cue 的时间自动同步。见[衔接约定](../adr/2026-10-27-short-gap-display-handoffs.md)。

ASS 回读校验移除 override 标签后比对可见文字，允许排版额外插入 `\\N`，仍要求源文字符和显式换行；长英文与手动多行译文不再因自动换行误报失败。

<!-- multisite-links-20261026:start -->
## 2026-10-26：多站点链接与字幕

`media/link_catalog.media_url` 校验 HTTP(S) 视频候选：保留 YouTube 单视频规范化，Bilibili 标准视频指定单个分 P，其他站点交由受管 yt-dlp 解析。catalog 保留 extractor 与实际视频 ID，任务、字幕身份、下载清单及封面缓存都区分平台；下载和字幕重试前重新解析并核对平台/ID，避免短链接重定向或分 P 改变时混用素材。外部 ID 仅作标识，落盘文件名独立过滤路径字符、Windows 设备名和输出模板语法。

解析显式启用人工/自动字幕查询但使用 simulate，不在解析阶段下载文件。字幕表示支持临时 URL 或内联 data；请求头继承 extractor 与轨道设置，data 仅驻留于本次 catalog、不写入队列元数据。Bilibili 的内联 SRT 与 `ai-` 自动字幕进入现有原稿保留、SRT 整理及撤销导入流程，XML 弹幕不列入字幕。非 YouTube extractor 不要求同时返回两个字幕字典；实际查询警告仍标为 incomplete，在完整窗口与快贴卡提示可用 Cookie 重试。通用媒体缺少 codec 元数据时仍可选择；DRM 与纯图像格式仍过滤。


<!-- multisite-links-20261026:end -->

<!-- daily-window-link-20261026:start -->
## 2026-10-26：窗口与链接下载合流日常

链接流程沿用下载清单、不可覆盖的字幕原稿和一次可撤销导入。接入当前分组工具栏与独立 AiCleanupDialog；合并下载字幕时，原翻译记录按日常规则归并到 merge_sources，下载轨道 / 时间区间和父字幕身份随来源存档保留；后续校对只使用该素材实例的父记录。窗口模块保持 R6 原生标题移动和操作代次合同。
<!-- daily-window-link-20261026:end -->

<!-- window-drag-20261026:start -->
## 2026-10-26：主窗口拖动与状态恢复

Windows 主标题空白、Studio 文件名 / 状态及工具栏空白通过 `app/window_native_frame.caption_hit` 返回 HTCAPTION，系统完成阈值、最大化还原、移动与取消。按钮仍是客户端控件，边缘命中维持物理坐标；原生缩放样式仅保留 WS_THICKFRAME，自绘标题外观不变。真正全屏不拖移或缩放。

`app/window_constraints.WindowBounds` 是移动控制权与延迟任务代次的所有者。原生按下与 WM_ENTERSIZEMOVE / WM_EXITSIZEMOVE、客户端 TitleDrag fallback 共享保护期；交互期间不主动约束位置。用户放下后只要求标题可操作，可越过工作区底边；初次、历史、显示器恢复和父内对话框另按严格规则。新意图取消旧回屏 / 修复任务。

稳定普通窗口的逻辑矩形单独记录，状态转换中的矩形不采集；显式最大化与还原在原生边界完成，再同步 Qt。Qt 负责 WM_DPICHANGED 缩放，原生边框 / 工作区使用物理像素，屏幕原点不重复缩放。客户区与系统不可见缩放外框分开验证。

窗口原因日志复用现有异步诊断系统，按需开启，记录 actor / reason / generation 及原生视频子层快照。没有修改播放时钟、播放器或工程格式。[决定与坐标规则](../adr/2026-10-26-window-drag-ownership.md) · [计划与实测](../exec-plans/completed/2026-10-25-window-drag-ownership.md)。
<!-- window-drag-20261026:end -->

## 2026-10-26：链接下载与字幕原稿导入（开发源码）

首页与工作台共用 app/link_download_controller.py、link_download_dialog.py。media/link_download.py 管理受控 yt-dlp 子进程，link_queue.py 串行调度/恢复并合并通知；link_catalog.py 用真实轨道字段建立身份，link_subtitles.py 解析原稿，link_manifest.py 保存相对路径/哈希、同目录发现与搬家恢复。媒体 ingest 在原后台线程准备配套字幕，drag 使用 MediaCompanionCommand 一次提交。

projects/link_import.py 在副本上验证，再通过现有 runtime transaction 与 QUndoCommand 一起提交媒体、字幕、来源和翻译记录。Caption receipt 保留素材实例和源/工程映射；timeline/link_timing.py 单独处理片段起点、文本变更失效与素材移动。无声学证据时不造词尾，跨剪切且不能可靠分词则保留文字、提示检查。

下载后 AI 使用原服务配置与文本工具，下载工程默认轻度选项、后台预览；projects/link_cleanup_validation.py 整批验证 ID/原文/字段。翻译按区间和来源建立已有显示组，歧义行留存。project_id + session.generation 防止跨工程回写；新建/替换另外核对 revision，完成保持暂停。[ADR 0150](../adr/0150-link-download-source-receipts.md) · [使用与证据](../link-download.zh-CN.md)。

<!-- av-split-20261025:start -->
## 2026-10-25：双击素材在左侧预览；视频 / 音频分开拖进轨道；「分离音频」（16:28 换入日常）

白话：用户要「像 Premiere 一样」先看素材、再只拖画面或只拖声音。以前媒体池双击 = 加到所选视频轨，没有拖动，A 轨上的声音总跟着视频片段（删了会再生成）。现在双击素材，左侧字幕列表的位置换成素材预览；预览下的「视频+音频 / 仅视频 / 仅音频」拖到时间线（点一下加到播放头），媒体池的行也能直接拖；视频片段右键「分离音频」把画面和声音拆成两个片段。源码分支 `claude/glossary-av-split-20261025`。

- **预览**（`studio/studio_source_monitor.py`）：`cue_list_panel` 里加了 `cue_list_stack`（第 0 页是原来的滚动区，第 1 页是第一次用时才建的 `SourceMonitor`），分割器、布局保存和用到 `cue_list_panel` 的代码都不变。预览用自己的 `MpvCanvas` 子类（`_studio_page()` 返回 None，与「查看原片」同一做法），声音由它自己的 mpv 出；它开始播放时主工程暂停，主画面 `playback_state_changed` 变成播放时它暂停；切换工程时关闭（`studio_project_controller` 关「查看原片」的同一处）。预览从不改工程。
- **拖动**：自定义 MIME `application/x-2byteasr-media-part`（`{asset_id, part}`），三个按钮在拖动距离后开始 `QDrag`，媒体池 `_AssetTree.mimeData` 给整段素材。页面 `dragEnter/dragMove/dragLeave/dropEvent` 先认这个 MIME：`dragMoveEvent` 按指针下的轨道算 `placement_plan` 并调用 `timeline.set_media_drop_preview` 画落点（新建轨时虚线并写「新建视频轨 / 新建音频轨」），不在轨道上则拒绝；放下即 `media_graph_command(... apply_placement)`，一步撤销。外部文件拖放走原来的路径。
- **落点规则**（`timeline/studio_media_pool.placement_plan`）：画面去指针下的视频轨（该时段空、未锁、非 V1；视频+音频时它的 A 轨该时段也要空），否则所选视频轨、再否则第一条空着的上层轨，都不行就新建；V1 仍由主剪辑维护（同「加入所选轨道」）。声音去指针下的普通 A 轨（该时段空、未锁、不是多音轨跟随轨），否则新建一条独立音频轨（`create_audio_track`）。素材没有画面时「视频+音频」就是仅音频，没有声音时就是仅视频。
- **不新增工程字段**：仅视频 = `VideoClip.audio_enabled=False` 且没有连动音频片段，`_ensure_linked_av_contract` 不再给这种片段补连动片段，`_sync_stream_lanes` 也不给它建 / 填多音轨跟随轨；已经有连动片段的片段关掉「此片段启用音频」行为不变（连动片段保留）。仅音频 / 分离出的音频 = A 轨上 `linked_video_clip_id` 为空的 `AudioClip`，契约本来就保留它、音频图按独立音频播放它。
- **分离音频**（`detach_clip_audio`，片段右键菜单）：视频片段 `audio_enabled=False`，原连动片段改成独立片段（新 id，时间、音轨、增益不变），之后各自移动、删除；多音轨素材暂不支持（菜单写原因），没有连动音频的片段不显示此项。V1 片段也可以：`sync_primary_video_track_from_sequence` 复制原片段，这个标记跟着保留。
- 已知限制：之后拖动视频片段时，A 轨上的独立片段可能与新的连动片段重叠（放下时会避开，移动时不检查）；源监视器没有入点 / 出点；系统拖放循环只在单元测试与真实窗口里用 Qt 拖放事件验证（隐藏桌面没有鼠标）。
<!-- av-split-20261025:end -->

<!-- settings-on-demand-20261025:start -->
## 2026-10-25：「应用设置」分类按需建立、没改过的窗口复用（日常设置代码上的实现）

白话：以前每次点「应用设置」都把八个分类全部建好（快捷键、存储、外部 AI 等），约 2 秒才能操作；现在只建当前分类，没改过的窗口下次直接再显示。下一段 Codex 的设置部分写在 10-21 之前的设置代码上，没有并入日常；这里是在日常现行代码（含 `settings_lifecycle`）上的重做，源码分支 `claude/settings-on-demand-20261025`。

`ApplicationSettingsDialog`（`app/application_settings_ui.py`）构造时只放各分类的占位页并建立「工程与保存」；`_select_section` 在第一次选中某分类时建立它，`ensure_section(名称)` 供深链接（`initial_section`、功能搜索）使用。读取某分类的控件属性（如 `dialog.storage_panel`、`dialog.theme_gallery`）会经 `__getattr__` 先建立该分类但不切换页面，验收脚本和保存流程照旧读取；内部判断“是否已建立”只看实例字典（`dialog.__dict__.get(...)` / `section_built`），不会顺带建立。分类建好、先整理控件宽度（`prepare_controls`）再放进窗口——若先放进已显示的窗口，窗口样式表先作用，组合框高度会被定成 36 px，150% 时与一开始就建好的不同；窗口已显示时再补界面缩放（`ui_zoom.apply_to`）和界面语言，与窗口显示时的顺序一致。快捷键面板分批列出，窗口显示后才加的行同样补这两步。改动判断逐个输入比较它建立时的值（`_values()` 只列改过的输入和未保存的快捷键），浏览分类不算改动；存储迁移、MCP 撤销这类当场已保存的操作用 `accept_external_value` 更新单个输入的基准。MCP 页在被选中时刷新一次、显示期间每秒刷新，其他时候计时器停止。

`open_application_settings`（`app/application_settings.py`）每个主窗口最多留一个已关闭的设置窗口（`_application_settings_cache`），条件是取消关闭、没有改动、存储面板没跑过扫描或清理（`reusable()`）。下次打开先算 `_dialog_cache_stamp`：设置文件内容与修复提示、工程目录、模型／运行环境／用户数据位置、存储策略与清理记录、主题、语言、界面缩放、帧保存位置、高级设置来源控件、快捷键、MCP 设置、工作台页面、是否提供“重置布局”；任何一项不同就删掉旧窗口重建。复用时 `prepare_reuse` 换上这次的回调（清除最近记录、重置布局）、回到第一个分类、按新窗口居中、清掉 MCP 页上次的提示。保存后不复用。没去过的分类保存时沿用设置文件里的值；存储策略、MCP、模型下载目录、快捷键、主题只在对应分类建立过时才写。设置窗口改由主窗口持有（以前是打开它的页面）。`settings_lifecycle` 的单实例、构建中防重入和出错清理不变：窗口显示期间 `_<kind>_settings_dialog` 指向它，关闭即清空；缓存另存，出错的那次不会进缓存。[计划与验收](../exec-plans/completed/2026-10-25-settings-on-demand.md)
<!-- settings-on-demand-20261025:end -->

<!-- ui-navigation-20261024:start -->
## 2026-10-24：主页切换、设置与首次工作台构建

返回识别主页现在保留一个暂停的工程会话，显式进入工程库、换工程、退出才关闭。`StudioProjectFlowMixin._request_return_home` 保留撤销、选择与位置；`MpvCanvas.set_navigation_visible` 和页面的展示结果定时器在隐藏时暂停，在显示时恢复。自动保存仍运行。`StudioReadiness` 按文件身份决定恢复或重读，手动保存成功同步自己的身份戳。

首次入口都经过 `MainWindow.open_studio_project`（含顶栏和启动工程库）。正在构建的实例不出现在 `built_page`；加载页绘制后，`StudioWorkspaceBuilder.build_steps` 与样式面板步骤逐次在 GUI 线程执行。返回主页暂停同一个实例，重新进入只处理最新请求；完整控件和信号建立后才开始工程／媒体就绪门。失败和退出先等音频线程结束再删除对象，不从工作线程操作 QWidget。

设置只建立所选分类，缓存一个未修改且输入签名未变的窗口；保存、放弃修改、配置变化、工作台实例变化及存储扫描使缓存失效。快捷键先持有完整绑定数据，再按约 12 ms 工作片分批创建行；隐藏停批次，显示续建，导入、重置、保存覆盖尚未显示的绑定。数据模型不因为控件还没创建而缺项。播放器载入不再自动播放；暂停零点时也直接显示工程总时长。

这是新的页面生命周期约定；历史段落中把返回主页作为工程关闭边界的描述不再适用于这条入口。详见 [ADR 0149](../adr/0149-home-suspends-studio-and-incremental-entry.md) 和[验收计划](../exec-plans/completed/2026-10-24-ui-navigation-responsiveness.md)。源码、候选与日常状态分别记录，未验结果不写成完成。
<!-- ui-navigation-20261024:end -->

<!-- multi-audio-tracks-20261024 -->
## 2026-10-24：多音軌素材——每條音訊串流一列，識別前選音軌（源碼，未打包）

以前含多條音訊串流的 MP4／MKV 只顯示、播放和識別一條（探測只取第一條，A1 片段固定 `0:a:0`，波形以檔案為鍵）。現在：

- **探測**：`media/audio_streams.py` `probe_audio_streams` 每條音訊串流一筆——相對序號 `ordinal`（FFmpeg `0:a:N`）與檔案內絕對索引 `index` 分開存，加上編碼、聲道與佈局、語言、標題（title／MP4 name／非預設 handler_name）、預設旗標、相對容器起點的 `start_ms`、時長（含 MKV `DURATION` 標籤）、能否解碼。經 `MediaMetadataSnapshot.audio_streams`（schema 4，不進指紋）→ `MediaIngestResult.audio_streams` → 素材 `audio_metadata["streams"]`。單條立體聲或 5.1 仍是一筆，不拆聲道。
- **資料模型**：其他串流 = `AudioTrack.stream_ordinal >= 0` 的跟隨音軌（`linked_video_track_id` 指影片軌，不進 `av_track_groups`）。`_ensure_linked_av_contract` → `_sync_stream_lanes` 讓片段跟著影片片段剪切、修剪、移動、變速，片段 id `audio-<影片片段>-a<N>`，增益與停用屬於使用者。新軌預設靜音；A1 新片段播放檔案預設串流。每個（素材, 影片軌）只建一次，記在素材 `audio_metadata["stream_lanes_for"]`（跟著撤銷快照），刪掉的軌不會重建；舊工程重開探測後補一次。驗證不改片段的串流序號。`stream_ordinal` 只在跟隨音軌寫入（`audio_track_payload`），普通工程檔與之前逐字相同。
- **路由**：`capture_audio_graph` 把跟隨音軌當獨立路由 id（靜音／獨聽按自己的軌，不受 A1 靜音影響，所以「靜音 A1、打開 A2」就是換配音）。`capture_lane_audio_graph` 給識別與試聽只取一條軌：不看靜音、獨聽、片段音訊開關，保留停用片段、空隙、變速與交叉淡化。
- **晚開始的串流**：音訊層帶 `stream_start_ms`；`playback.audio_engine.stream_lead_filter` 只在片段起點早於串流起點時補前置靜音，匯出／識別混音、播放解碼、播放混音同一規則。第一條串流不帶，命令與之前相同。FLV 索引副本只用於 `0:a:0`。
- **波形**：快取按串流（`waveform_cache.stream_suffix`、`WaveformMetadata.audio_stream`、時間軸 `waveform_cache_slot`），解碼 `-map 0:a:N`；起點用該串流自己的（`timeline.audio_stream_lanes.stream_time_mapping`），後續串流快取的起點不符就重建；繪製時窗口早於起點的部分不畫。先產生各 A 軌的波形，其他串流在背景接著做。
- **時間軸**：跟隨音軌排在所屬 A 軌正下方（左側細線連到 A 軌），標頭第二行「音轨 N｜標題」，懸停顯示檔名、完整名稱、編碼、時長、起點、預設、技術索引與靜音說明；A 軌標頭「⌄ +N」收合／展開（`studio_state["audio_stream_lanes_collapsed"]`，只是檢視）。
- **識別入口**：`studio/audio_track_picker.py`。時間軸上有多音軌素材且可識別的音軌 ≥ 2 時，識別字幕的開始鍵先開「选择要识别的音轨」：列出各軌（名稱、語言、聲道、編碼、時長、晚開始、預設、目前靜音、不能解碼的原因、上次失敗原因）、試聽／停止（`playback.cue_audio_preview.plan_lane_preview`，從播放頭附近解幾秒；換一條先停上一條；試聽時暫停主播放，關窗後恢復）、已選數、多選說明、會替換幾條／保留幾條。預設勾選：時間軸上選中的音軌 → 本工程上次的選擇（`studio_state["recognition_audio_streams"]`，鍵是素材指紋＋序號＋絕對索引）→ 檔案預設音軌 → 第一條。單軌素材（含立體聲、5.1）照舊不出視窗；沒有音訊、探測失敗各有說明，不開識別。
- **後續工具**：字幕試聽／重新對齊（`plan_cue_preview` → `caption_audio_lane`）和局部重新識別（`studio_reasr._caption_stream`）依說話人的來源音軌取聲。
- 真實窗口：`scripts/verify_multi_audio_tracks_headed.py` → `acceptance/multi_audio_tracks_audit.py`（場景 `multi-audio-tracks`，自己合成語音媒體、本機模型）。計畫：[多音軌匯入與識別選軌](../exec-plans/completed/2026-10-24-multi-audio-track-recognition.md)。

## 2026-10-24：字幕可見性與 FLV 主編碼停頓

時間軸眼睛開關寫入既有 subtitle_track_visibility，並推進保存／視覺 revision。export_project_snapshot 在同一副本依說話人、軌道／組可見性及匯出範圍篩選；既有雙語模式繼續由共用 display_cues 決定語言層。沒有可見字幕時不建立 ASS，不啟動字幕渲染，影片圖與音軌仍正常匯出；獨立字幕檔匯出保留。快照與影片圖同源，背景工作不重讀即時開關。

影片匯出先保持 timeline-content-v2 時鐘。仍為 FLV 的來源重用 IndexedMediaCache 的經驗證封裝副本，讓每個剪輯只做有限 preroll，避免反覆解碼原片前綴。有時間戳空洞時仍先走原來的連續時鐘副本。原工程的來源路徑與剪輯座標不變。無損封裝需要一次性快取空間；失敗不偷偷換時鐘。

encoding_observer 每約 0.5 秒讀影片幀、影片時間、短視窗速度、CPU／記憶體／I/O 與可取得 GPU 活動。5 秒無影片進展只觸發紀錄，不殺程序。文字日誌以有界佇列異步寫盤，慢日誌磁碟不阻塞 pipe 排空；記錄不完整會明記。原生與靜態字幕流程分開顯示編碼、封裝收尾、完整解碼驗證。詳見 [ADR 0148](../adr/0148-export-visibility-and-seekable-inputs.md)。

<!-- macos-compatibility-20261023:start -->
## 2026-10-23：Mac Qt 預覽的最終畫面

獨立相容候選中的 QtEmbeddedVideoSurface 擁有影片、字幕及變換框的最終繪製順序；VideoCompositionScene 只生成／發布影像並接收互動，不能再在上方 QWidget 重畫影片。暫停切雙語須在 ASS refresh 完成後請求最後 revision 的字幕場景，維持原播放時鐘、不靠 seek 刷新。驗收檢查完整 canvas 真實字幕像素及原生整窗 PNG，不能只看 raster 產生／發布成功。此分支尚未合入共享工作樹；Windows mpv 分支保持原邏輯。[決定與驗收](../adr/0146-macos-native-compatibility-contract.md)。
<!-- macos-compatibility-20261023:end -->


## 2026-10-23：工程音訊與字幕全局幾何

匯出工作區區分影片／音訊。音訊在 run_render_job 最外層分派至 audio_delivery，凍結既有 audio_graph 並重用 compile_audio_mix；不建立 ASS、影片圖或預覽截圖。FLV 純音訊按連續樣本時鐘裁切；輸出經完整解碼、時長／取樣率／聲道驗證才原子發布，WAV 支援 RF64 auto。

字幕共用位移／倍率保存在 studio_state.caption_group_transform，預覽與匯出經 display_cues 套用一次。個別編輯反算回語言層座標；一次套用全部只改位置／縮放，保留內容與字級證據。手勢只更新可見字面，結束提交一次，選取／工程／revision 改變即取消。詳見 [ADR 0147](../adr/0147-workbench-audio-and-shared-caption-transform.md) 與[本輪計畫](../exec-plans/active/2026-10-23-workbench-audio-global-performance.md)。

## 2026-10-22 深夜：工程库分页、动效格延迟建立、译文行选中、默认字幕轨 v3（测试候选）

- **工程库**（`studio/studio_hub.py`）：`_LIBRARY_PAGE = 10`，每批不超过还差的数量，起了头的一行补满；`_library_scrolled` 只在用户确实往下滑、离底部不到 1/3 屏，或内容还撑不满一屏时加一页。卡片 / 列表名字用 `display_project_name(record, read=False)`（`projects/project_display_name.py`：没读过的文件不解析，`name_needs_read`），`_queue_display_name` 交给 `library-names` 线程读，经 `_NameRelay.ready` 回界面线程更新标题与提示。
- **动效页**（`caption_style/motion_inspector_ui.py`）：`MotionInspector` 建页面时只建阶段栏、参数行和每阶段的空网格；`showEvent` 第一次显示后按当前阶段 `_build_tiles`，切换阶段再建该阶段。内部读 `_cards`；外部读 `cards`（属性）会把所有阶段一次建好。
- **译文行选中**（`studio/studio_timeline.py`、`studio/studio_ui.py`）：`selected_lane == "translation"` 表示单选时点的是该字幕的译文块（选中别的字幕或多选时清掉），译文块画选中边框；E（`_shortcut_edit_at_playhead`）先看 `_edit_selected_translation`，是则打开时间轴译文编辑框（与双击同一路），否则照旧编辑播放头处字幕。
- **默认字幕轨 v3**（`recognition/speaker_roles.py`，ADR 0106 修订）：按字幕条数取前 N 位（同数比说话时长），N 来自 studio 偏好 `speaker_main_tracks`（`projects/studio_project.speaker_track_preference`，默认 2，可选 1/2/3/5/8），工程单独选的记 `cap_chosen`。`studio_project_controller` 打开工程时 `refresh_automatic_roles` 把自动分组的旧工程或默认值变了的工程重排；应用设置保存时对打开中的工程做一次可撤销的重排。
- **跳转暂停**（`studio/studio_video_canvas.set_paused`）：`_seek_hold_entering` 时暂停不带位置（不对齐旧画面）、不在旧位置准备音频尾巴。
- **识别方案**（`recognition/recognition_plans.py`）：删去 speed / low_memory / transcribe_only / api（`REMOVED_PLANS`，档案里的读成 custom）；`moss_pro_qwen` 带 `api_provider="mosi_moss_pro"`，`matching_plan(provider=…)` 只认该服务；主页选中时设好服务，没存 Key 就打开「申请与设置 API」（`MainWindow._remind_plan_api_key`，每方案每次运行一次）。
- **「识别字幕」弹窗（2026-10-23 用户选的方案 C）**（`studio/studio_media_flow._open_recognition_sheet`、`studio/recognition_role_rows.py`）：两张等高、同样内边距的卡片，标题栏同高（`CONTROL_HEIGHTS["default"]`）。左卡 `recognitionPlanCard`：「识别方案」+ 方案下拉，下面三行 `RecognitionRoleRow`（logo、角色色的角色名、加粗的短模型名、`LanguageBadges`、带图标的 `StatusChip`、点一行打开主页的模型弹窗；关掉弹窗没换就保留弹窗里的方案）。行的内容来自 `MainWindow.recognition_role_state(backends, provider)`——主页角色卡也用它，弹窗传自己的三个选择和方案的云端服务（API 只显示服务短名 `short`）；没有主窗口时只用模型目录（`catalog_facts`，不说就绪）。语言牌照：界面语言那一个排第一（不支持也显示、划线），再接其他支持的，放不下的并进 `+N`（模型本身是“50+”时写“共 50+ 种”）；整行自己画，宽度变不会改尺寸提示。右卡 `recognitionSummary`：「这次识别」+ 文件名 + 右上角「AI 设置」，词库（`MenuComboBox`：和其他下拉同一种控件，打开的是勾选菜单）、翻译（原文 / 双语 / 只显示翻译 + 目标语言）、仅本地识别、唯一主按钮；还缺什么只在行的状态牌照和主按钮提示里说。说话人不再单独选（`speaker_strategy.resolve` 跟随主力转写，原来的下拉运行时本就不读）。翻译只管这一次：`request_options` 带 `subtitle_output` / `translation_script`，主窗口 `_studio_recognition_context` 记下，`studio_translation_choice` 在开始识别时盖过主页的选择（AI 没连上仍是原文），主页设置不变。
- 验收：`scripts/verify_feedback_20261022_headed.py`（场景 `feedback-20261022`）；`scripts/verify_recognition_sheet_headed.py`（场景 `recognition-sheet`：两栏等高、行不被拉高、名字不截断、语言牌照、翻译锁、MOSS Pro 方案、模型弹窗来回）；闪退复现 `open-after-idle`；跳转测量 `verify_playback_hitch_headed.py --seeks`。

## 2026-10-22 晚：编辑的成本只和改动有关（卡顿阶段 1–3，10-22 21:50 换入日常）

来自 report-eb10（2090 条双语、62 MB 工程），约定见 [ADR 0145](../adr/0145-edits-cost-what-they-change.md)，数字见[计划](../exec-plans/completed/2026-10-22-editing-stall-crash-user-report.md)。

- **冻结数据按对象共享**：`StudioRevisionStore` 里没变的字幕 DTO、样式和冻结值沿用同一对象（结构性改动也逐条按内容沿用，`_reuse_equal`）。识别证据每行冻结成一段 marshal 字节（`FrozenBlob`，读取时才检查是否纯 JSON）；自动保存快照沿用见过的行对象，正式保存 `refresh_persistence(deep=True)` 逐行比字节，自动保存后 `projects/evidence_idle_check.EvidenceIdleCheck` 在界面线程空闲时分片复查就地修改。生成记录、编辑历史、原始输出按 marshal 签名沿用。
- **字幕预览增量**（`rendering/caption_playback_cache.materialize_captions`）：DTO 没变、译文 / 逐字收据 / 词级覆盖没变、所用样式（含基础预设、说话人样式）、配方和默认样式没变的字幕沿用显示字幕和已准备的帧；动效变了只让帧失效。视图状态、手改记录、审核标记不触发重建；其他状态变了整份重建并记 `CAPTION_REBUILD` 原因。说话人姓名版面看相邻字幕，总是整份重建。300 条以上的整份重建交给常驻工作进程（`rendering/caption_display_actor.build_in_worker`）。
- **自动保存**：`projects/frozen_json_text` 按冻结对象身份沿用编码文字，约 4 MB 一块写和求指纹；第一次写检查点（带 `checkpoint_id`），之后写 `<检查点>.overlay`（变了的顶层字段和证据行）；`load_project` 套用对得上的增量，恢复用增量时间，`discard_autosave` 连增量与边车一起删，存储清理的素材引用检查把增量套在检查点上读。
- **正式保存 / 打开**：`SubtitleProject.from_dict(owned=True)` / `validate(owned=True)` 对刚解析或刚解冻的数据不再深复制；正式保存用 `_private_project_payload` 代替 `asdict`，证据与生成记录直接从冻结值排版（`pretty_document_pieces`），没改的行沿用上次保存的文字；文件与原算法逐字节相同。
- **常驻工作进程**：`system/resident_worker.py`（spawn，`"twobyteasr.模块:函数"`，发送带期限，失败返回 None 由调用方自己做）。用于整份字幕重建、首次保存时未编码的证据行（`FrozenTextCache.prefetch`）。
- **撤销**：说话人命令（`SpeakerStateCommand` 及子类）只存变了的字幕与前后顺序，`validate(owned=True)`；兼容提交 `changed()` / `model_changed()` 不再为每条字幕留回滚副本；拆分时译文快照用 marshal 复制。`ReplaceCuesCommand`（批量改全部字幕）仍存整表。
- 其他：ASS 预览无临时覆盖时不再解冻重冻配方；内置动效只校验一次；渲染环境检查 30 秒内沿用；进程诊断每轮一次系统进程快照；查找指纹的证据部分逐行求、沿用没变的行。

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
- 工具栏：`chinese_script_button` 不加进工具栏，只经 `_studio_toolbar_overflow_widgets` 出现在「•••」的子菜单，也移出 `_hub_toolbar_hidden` 与收起顺序（否则切回工程库时会被 `setVisible(True)` 显示成无父窗口的按钮）。`report_problem_button` 显示「回报问题」文字，`emphasis="warning"` 由 `studio_qss` 画警示色外框，插在 `bilingual_toggle_button` 之后；「•••」插在导出前的分隔线之前，所以 `studio_render_button` 是窗口按钮前的最后一个命令（用户要求压制成片固定在最右）。替换后重新预览时，若剩下的各条字幕处数正好等于用户没勾的那些（`_skipped` 计数），全部保持不勾，第二次 Enter 不会换掉它们。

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
- **首次选择与新手教学**（`quick_setup.py`、`home_tour.py`、`guide_steps.py`）：全新安装首页出现后弹一次 `QuickSetupDialog`（只列这台电脑能用的方式；2026-10-21 起云端 MOSS Pro + FireRedASR2 排第一并默认选中，没有可用 NVIDIA 显卡时时间轴换成 Qwen3 对齐，“选好后带我走一遍新手教学”默认勾选，云端方案的时间轴模型在教学结束后才开始下载；卡片动画是 `assets/onboarding/*.webp`，由 `assets/onboarding/source/scenes.html` 经 `scripts/render_onboarding_frames.mjs` / `render_onboarding_scenes.py` 渲染，空闲显示静止图）。之后 `GuidedTour` 按 `tutorial_steps(window)` 走。2026-10-22 起只有一套（用户：看到“进阶”会以为已经学够了），计数分两章「做字幕」「改字幕」（2026-10-24 起工作台另成一章「工作台」，每章不超过 20 步）、几选一的步骤只算一次：识别方案（2026-10-24 起是第一步，在放入演示视频之前，原来的欢迎卡并入；比较窗口和首次安装的选择窗口上方多一排「视频里主要说什么话？」——简体 / 繁体中文、日语、英语、韩语按钮加「其他语言」下拉，默认是首页已选的语言，首页是“自动”时按界面语言；中文的字幕时间用 FireRedASR2，其他语言用 Qwen3 对齐（`quick_setup.plan_backends`，与 `recognition_plans` 的日语 / 外语方案同一组模型），两张卡的模型名、说明、下载大小和要点跟着变，下面一行写推荐理由；选定后首页「视频里说的话」同步保存，教学结束后下载的也是这一组；刚在首次安装的选择窗口选过时（`_after_quick_setup` 设 `_tutorial_plan_chosen`）这一步不再自动弹出，只写“刚才选好了「…」· 语言”；否则步骤出现后 `auto` 自动弹出 `QuickSetupDialog(compare=True)`（2026-10-23 起等这一步停稳再弹、只弹一次：上方的「还差一步」横幅由后台检查晚一点加上，会把目标往下推，以前只在 0.45 秒时试一次就错过）：只有云端和本机，每张卡写好处 ✓ 和要注意的 !，预选现在的方案，下载留到教学结束）→ 放入演示视频 → 主力转写（按方案三选一）→ 字幕时间轴（2026-10-24 起小字按所选语言写用哪个模型）→ AI 智能断句（没连接时写明 AI 断句、翻译字幕、术语库校对都要 API Key，主按钮打开 AI 设置，「先不设置」用 `goto` 跳过）→ AI 设置窗口里的五步（`host`：服务选 DeepSeek、申请教程、贴 Key、测试连接、要不要开启——「保存并开启」/「先不开」，写明不开的后果）→ 游戏名 → 术语库校对 → 视频里说的话（2026-10-24 起不再有语言按钮，只指出换视频时在哪里改）→ 字幕显示 → 演示结果 → 导出 → 词库校对 → 工作台（2026-10-24 起在“拖动两端 / Q W”之后多四步，都在演示的「这期纪行的奖励还挺划算」上做：C 剃刀点两下切成三段 → B 合并工具把一段拖到相邻那段 → Shift+Q / Shift+W 波纹合并把剩下两段合回一条（`optional`，已经只剩一段就跳过）→ T 在播放头新建一条字幕，接着「Enter 保存」；按键名读快捷键设置（`shortcut_registry.tooltip_key`，动画里的键帽由 `tour_motion.refresh_keys` 读），每步有 `tour_motion` 动画和「帮我做」。交互步骤没指定 `focus` 而键盘已在目标里（T / E 打开的编辑框）时不再把焦点拿回主窗口）（以前：2026-10-15 起分两段；2026-10-21 按“AI 小白”重写：`basic` 13 步，首页→演示结果→导出字幕，每步一句话加一行小字 `note`；主力转写卡打开 MOSS Pro 申请指南（可跳过），字幕时间轴一步说明“时间更准”，AI 一步要求填 API Key（推荐 DeepSeek，没有“下一步”，“稍后再填”可继续，任何地方不再说“不填也能出字幕”）并接着测试连接，翻译一步对着语言行；最后一步「继续学进阶」是大主按钮，`next_part` 在同一个教学层换成 `advanced` 20 步：演示结果→词库校对→工作台；「说明」菜单也能单独进入进阶）：压暗窗口、框住真实控件（也可以是控件的一部分，如时间轴上的一条字幕、校对列表里的一处建议），`TourStep` 可带动作按钮（`advance=True` 的按钮做完才前进）、`ready` 条件（最多等 20 秒，`optional` 步骤不等）、`anim`（2026-10-21 起由 `tour_motion.py` 按当前主题现画：角色卡、工作台时间轴与字幕块、字幕行、按钮等程序自己的样子，用程序的 Font Awesome 图标，界面词跟随界面语言；没有对应场景的名称才用 `assets/onboarding/tutorial/<名>-<dark|light>.webp`）、`interactive`（按键交给 `focus` 指定的控件，外框呼吸两次，只重画外框）、`done`（每 0.06 秒检查，页面切换时立即检查，做完自动下一步）、`click`（框内点击改做演示动作，如「开始生成字幕」→演示结果）与 `page`（「回到教学」时回到该步所在页面）。2026-10-14 晚上起：Windows 上教学层是主窗口所属的透明工具窗口（`Qt.Tool`、无焦点、`WA_TranslucentBackground`），不是子控件——作为子控件时，工作台原生视频画布一出现，Qt 就把它也变成原生子窗口，盖黑视频与字幕并在外框移动时闪烁；macOS 仍用子控件。框内透明并设窗口遮罩，点击直接落到页面；键盘焦点始终在主窗口，应用级事件过滤器只在非交互步骤接管 Enter / ← / → / Esc。换步分三段：`wait`（等页面与目标就绪；2026-10-22 起不再等目标连续 160 毫秒不动）→ `glide`（外框 220 毫秒滑过去，途中目标还在动就追着它，结束时还在动再补 120 毫秒，最多 6 次）→ `shown`（气泡淡入 150 毫秒：教学层画气泡的一张截图，结束才换成真控件；2026-10-24 起这张图用 `render(..., DrawChildren)` 画进透明图——`grab()` 会先用调色板窗口色填满整块矩形，淡入时四角出现方块；以前用 `QGraphicsOpacityEffect`，每帧把富文本和动画离屏重画）；真实窗口里换一步的中位从约 600 毫秒降到约 390 毫秒；气泡位置只在这时算一次：全尺寸 / 紧凑 / 去掉动画三档里取离外框最近、不压住外框的位置（子控件方式下还要避开 `avoid` 给的原生窗口），只有正对外框时才画箭头；目标之后再移动则外框与气泡一起平滑移过去。目标所在页面被切走时：有 `done` 的步骤进入 `pending`（2026-10-22 起遮罩保留、去掉外框和气泡，`WS_EX_TRANSPARENT` 让点击穿过，12 秒后改成小条；以前整个隐藏，工作台打开的几秒里整窗先亮再暗——用户说的进 Studio 闪帧）；目标被页内弹层（`ModalHost`，如模型选择）盖住或没有 `done` 时进入 `away`（只剩底部「教学已暂停 · 回到教学 / 结束教学」小条），回到页面后自动接上。打开窗口的动作（`TourAction.modal`），以及任何用 `exec()` 打开的窗口（`SpringDialog.exec()` 用自己的事件循环和输入守卫，不设 Qt 模态）或 AI 设置窗口，期间教学进入 `dialog`：整个隐藏，窗口关闭后回到同一步。当前步骤的 `host` 窗口（AI 设置）例外：教学层用不抢键盘的 `SetWindowPos(HWND_TOP, SWP_NOACTIVATE)` 留在它上面（每步和窗口重新激活时），框住它里面的控件，窗口关掉就跳到这些步骤之后；macOS 的子控件教学层盖不到别的窗口，这些步骤跳过。工作台各步进入时先暂停播放。教学用 `sample_project.ensure_tutorial_project()`（每次重建，顺带删掉上次的自动保存），词库校对页的 `ai_stand_in` 在教学期间指向离线替身 `tutorial_ai_preview`（本机词库结果加上“派门→派蒙”两条 AI 建议）。演示数据只用教学工程：`MainWindow._tutorial_add_demo_media` 放入范例影片，`_tutorial_demo_completion` 在范例目录写 SRT 与报告后走正常的 `_handle_result`，但 `_tutorial_demo_result` 期间不记第一次任务、不弹完成提示；`_tutorial_finish` 移除演示素材并回首页。`onboarding/state` 的 `setup_offered` / `tour_done` 保证各只自动出现一次，升级用户不出现。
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
- **翻译**（`subtitle_translation.py`、`studio_translation_dialog.py`）：记录与状态派生、批次与上下文、校验、缓存（`<用户数据根>/cache/subtitle-translation-cache.json`，上限 2 万条）、取消与只重试失败项；对话框范围“只处理未翻译/失败/需更新”“全部（人工保留）”“选中”，显示服务与模型、费用与“只发文字”说明；未配置服务时不能开始。统计下方列出失败字幕（列表 # 编号 + 白话原因，来自记录的 `error`），「定位」选中该条、滚动列表、播放头跳到开头，连点依次跳；列表筛选挡住时切回「全部」，窗口不关（2026-10-27）。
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

2026-10-23 原视频坏数据包（用户回报 `MEDIA_PREFLIGHT … avcodec_send_packet() Invalid data`）：以前预检整段解码时只要一个包被解码器拒收就整份失败。现在预检索引、导出解码器和 CPU 首帧检查共用 `video_decode_worker.decode_skipping_damaged`：像 FFmpeg 命令行和 mpv 一样，被拒收（`InvalidDataError`）的包跳过、继续往下解；被标为损坏的帧两边都不收，那里沿用前一帧。`MediaIndex` 记下被跳过的包、损坏帧和「开头就坏」（这时片段开头沿用第一张能解的画面）；有跳过时不再要求解出帧数等于容器声明；一帧都解不出仍失败。从坏关键帧那一组开始的片段先退回半分钟重解，不行再从文件开头。预检回执（`.preflight.json`）和导出记录（`source_damaged_packets`）写明跳过了几个、大约在几秒。硬件首帧检查与预览副轨解码主循环不变。见[计划](../exec-plans/completed/2026-10-23-export-damaged-packets.md)。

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

最终完整 r4 独立入口为 `releases/local-completion-glossary-context-20261006/2ByteASR-r4/2ByteASR.exe`。自然实际DPR1.75与受控Qt DPR1.5两组各73检查、9张原始整窗通过，provider0、进程退出0；18张均逐张实际查看。普通窗口2047×1116逻辑px及默认最大化的底边均28逻辑px；自然最大化2194×1194的行距37–38，受控1.5最大化2560×1393的行距57，后者视觉更松但仍有界，不宣称两组同等密度。全部PNG的SHA、实际DPR、窗口/面板/行/按钮/滚动测量与视觉结论见[最终视觉复核](../../archive/source-relocation-cleanup-20261116/README.md)。

本证据回放真实旧299秒任务的50条字幕、r51词库和未记录场景，不代替新ASR、r57词库或新云端质量验收。极端4K逻辑高度超出真实4/6行信息容量时允许有界底部空白，不承诺无限填满。640×440窄窗初帧需下滚才能到动作，顶栏品牌缺末尾R；全部详情首帧亦需滚动。EN/JA标题与动作文字可读且完整，部分诊断、摘要模式、描述仍为中文，语言选择框仍显示中文；布局通过不等于完整本地化。受控Qt倍率不是物理系统DPI切换，静态截图不替代按钮执行或跨会话持久性。见[本轮计划](../exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)。

## 2026-10-06 旧工程显式预览与可复用初始位置

普通打开不静默改交接时间或初始排版。时间轴「调整」菜单（2026-10-18 起）一键提供“重新排版选中 / 全部字幕的位置”（`subtitle_layout_ui.rearrange_now`，与预览同一个撤销命令，默认保护手动坐标和关键帧）和衔接短间隙；交接结束时间预览与当前/已选/说话人/全部重新排版预览收在其「更多」子菜单，应用各自一次undo；工程变化使旧预览失效。重排默认保护手动坐标和关键帧，只有明确勾选才重置所选基础位置，关键帧仍保留。预览本身不写权威模型。

新布局按整个半开区间集合一次计算，使用可复用的等高band（当前cluster最大可见墨迹+装饰/运动+间距）。不同字形几像素差异不导致交接链逐层上爬；100条最多2并发的链只需2槽。人工位置/范围外cue是固定障碍，缺HTML测量或高度不足有明确提示。播放、暂停、seek、选择、resize读取已保存锚点，字幕端点与来源证据仍按识别层政策区分真实/未验证重叠。

`recognition-correctness`源码r11/冻结r1正常入口各117门、20张native窗口图与2张真实压制抽帧，旧48cue回放、预览/undo/redo、两次同名独立交付、手动/关键帧保护及正常词库保存通过。另以实际cold3保存的原ref从正常完成页打开57cue，媒体67.653s/AV双轨入点0、图/字幕摘要/锚点在播放seek/resize与保存后保持。异步waveform仅补未知时长；块取整不得扩写已保存媒体时钟。SRT/ASS/TXT/JSON各57valid，正常按钮实际压制15–28s MP4并查看规范字面。窗口阶段不重新推理、不等于真人声学听审；云端降级限制见[本轮交付](../../releases/local-recognition-correctness-20261006/README.zh-CN.md)。

## 2026-10-05 完成页宽幅与视频平均目标

本段覆盖下文旧完成页1120/小字体/12px网格与r7待构建目标。完成页用实际scroll viewport的6%双侧边距形成约88%内容宽度，3400逻辑px上限只保护超宽屏；导航父容器在完成页单独去掉12px top，摘要距导航28px。字体为摘要30/主卡22/正文15/辅助16px，折叠50、主卡196且服从字体内容最小高度、辅助52；共享三列间距18、排间16。长译文按三卡共同的最大文字高度自然增高，短窗用本地sizeHint防按钮压缩、超高内容滚动；不改全局DPI或缩放整页。正常GUI源验证及同构建候选DPR矩阵由本轮plan记录，离屏43项不是最终窗口签收。

**导出设置页版面（2026-10-24，方案 A，分支 `claude/export-page-redesign-20261023`，未进日常）**：`_setup_page` 左栏是「输出文件」卡（`export_setup_widgets.name_well`：前缀 / 后缀两个 `ExportAffixCombo` 做成色块，与文件名、扩展名同一个框）、「画面与编码」卡（`PresetChips` 绑定隐藏的 `preset` 下拉框；编码 / 分辨率 / 帧率 / 质量 / 音频用 `captioned` 包成说明在框里的字段，自定义尺寸 / 帧率 / AAC 码率随选项出现，显示隐藏用 `show_field` 连同外框）、两张 `FoldCard`（「高级编码」= 旧 `advanced_button` / `advanced_panel`，里面「专家编码设置」= 旧 `expert_button` / `expert_panel`；「只导出字幕文件」标题行带 `subtitle_export_button`，展开状态记在 `subtitle/export_fold_open`）。右栏预览下是重画的 `ExportTimelineSlider`（范围与两端把手）、`export_range` 的分段与 `ProjectRangeBar`（导出页把它的时长行和「清除范围」挪到下一行；右栏放不下时分段移到上一行，`_fit_range_row`），再下是 `fill_pills` 的摘要胶囊；`summary`、`range_label`、`complete_name_preview` 仍在但不显示。样式全在 `export_setup_qss`（接在旧 `_export_workspace_qss` 后面，限定 `QWidget#exportSetupPage`）。真实窗口检查：`scripts/verify_export_page_headed.py`（场景 `export-page`）。

`StudioExportWorkspace._render_settings` 以可见rate_control规范化一次RenderSettings并提交未失焦spinbox草稿；手动参数使预设/质量显示custom。`_job`接收该同一对象并捕获工程修订，队列去掉Qt瞬态再deepcopy冻结全部设置/AV图/工程。目标视频平均值与独立max_bitrate值分别构造，目标分支排除CRF/CQ。

`export_run_log` 在Python实际Popen和export-only Node子进程边界记录job-owned argv/完整stderr/退出/回退，透明段线程各自copy_context；原始媒体stdout不日志化。实际引用的 `-/filter_complex`/`-filter_complex_script` 文件按actual cwd保存脱敏文本及原/保存SHA，临时目录删除后仍可审查真实graph，缺失记read_error不重拼。cache hit仍可能有理想命令trace，实际launch只按processes/children日志判断。`export_bitrate` 在worker用呈现范围与video/audio packet字节独立测量，容器速率沿原completion_statistics单列。成功页显示请求/实测/实际模式，超过目标±10%保留文件并显式提示。正常159.4秒实际工程已单遍10327.761kbps，不触发两遍。普通ASS和staticAdvanced的direct AV graph请求copy均实际AAC192k；7处相关before/current精确分支不变，真正流复制未签收，不能引用早期错误摘要作为copy证据。Remotion ProRes4444字幕层不宣称完全无损，原源片直接进入最终合成。边界及实际用户CRF/队列/候选证据见[ADR0088](../adr/0088-effective-export-target-and-process-evidence.md)。

## 2026-11-10 当前字幕的临时避让与基准位置

以前的初始布局把自动上移永久存为锚点，删掉另一条后不回位；粗描边边界也可能低估。当前源码改为基准加临时位移：`style_resolution`恢复旧自动记录的原基准并保留人工transform优先，`collision_layout.solve_layout`只排当前实际可见字幕，冲突消失归零。新初始化只保存基准，不把临时位移写回工程或撤销栈。

`advanced_live_renderer.caption_ink_layout`与绘制共用字体路径、换行和墨迹锚点，再扩展描边、阴影有限模糊、发光、背景、装饰和变换。半开时间集合按出现时间及稳定ID排序，双语两层成组；每次向上移动重新检查全部相关障碍，左右分开不移动。统一PlayRes坐标的20px/1080安全间距含4px原生栅格差异余量；空间不足保留基准并显示提示。HTML沿现有显式主题边界测量，未测时警告回退。

`CaptionScene`在工作线程复用有界边界/场景缓存，现有时间索引提供活动对象，不每帧扫全工程。`StudioCueController.consume_state_delta`在既有视觉脏域通知末尾立即重新评估当前场景，因此暂停删除、改时、改字/样式、撤销重做无需下一次播放tick。轨道眼睛沿可见性通知；音频静音不隐藏字幕。修订/当前集合/视口/播放代际隔离异步结果，旧位置整层退出，新层原子替换。

`project_layout_schedule`在导出边界扫一遍活动区间；ASS、静态高级压制、完整高级合成及保存当前帧共用位移。ASS保留原事件动效时钟并移动矢量裁切；高级区间保留原句时钟，静态像素在位移后的最终位置绘制，不对已移动位置再次避让。保存和重开只保留用户基准并重建临时布局。时间轴开关现名“字幕自动避让”；显式基础位置重排仍按范围一次撤销。

实际源码窗口、mpv像素、两种分辨率及混合压制、6002条局部编辑的证据与限制见[本轮计划](../exec-plans/completed/2026-11-10-subtitle-collision-layout.md)；规则见[当前ADR](../adr/2026-11-10-current-caption-collision-layout.md)。下方2026-10-05检查数字为旧持久布局的历史证据。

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

最新当前GE43只读回放 [evidence-replay-r4/replay.json](../../archive/source-relocation-cleanup-20261116/README.md) 为 `(minimum, maximum)`：5条 `(3,3)`、37条 `(0,3)`、1条 `(0,2)`；missing0、partial38、范围unknown11、原始模型分歧26、当前或模型文字差异29、已知当前文字缺口2，分类可重叠。旧r2的35条名义full因字符比例补满空档，保留历史，不作最终统计。生产识别产物经 `create_studio_outputs` 新建另一身份的48条工程并执行/保存正常timeline：[recognition-to-new-project-r4/result.json](../../archive/source-relocation-cleanup-20261116/README.md) 18检查通过。hydrate前源域各48路观察、full4/partial44/unknown0；正常timeline局部观察MOSS48 / FireRed47 / Qwen48、partial44/unknown7/可信full重叠0/已知minimum0为41/missing0，原始投影分歧29/当前或模型差异31/已知文字缺口2。7条unknown缺exact native词钟证明，cue23 FireRed文字无法投影当前选中词范围；原50证据的48条三路原文字典保持，不能称模型未执行。

正常GUI曾暴露 `ensure_independent_captions` 扩大冻结范围、将cue48末词误标full/noReview；对应r3源域15项、旧109项及r5中间构建保留为历史。窄修后正常timeline末句投影前10字，Current12字、minimum0/temporal3/model-conflict=false/review=true，末词“情况”仍待检查；cue3一张同文卡有3支持者，但scope2570–3590ms相对当前2567–3683ms为partial。111项定向+37项交叉已全部重跑通过，详见recognition架构；[recognition-new48-source-r2/result.json](../../archive/source-relocation-cleanup-20261116/README.md) 正常源码61项主门及3个实际审核面板通过，包括cue48末词、同文局部三源卡与模型分歧卡，零新推理/模型调用。此处111/r2为中间记录；最终置信度修正115+37、source-r3 61+3、组合候选NEW48 67+3正常窗口均通过，详情与原件仍保留。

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

2026-09-20 本轮：`project_range`/`ProjectRangeBar` 统一工程 In/Out；`segment_lineage` 保留切割实例关联；导出/队列持有独立工程域快照与ASS，不依赖预览文件生命周期。`speaker_organization` 将统一/背景轨与身份原证据分开，批量操作为单条撤销命令；非MOSS新任务默认统一轨。`project_stack_layout`兼容入口仍读取初始化警告；2026-11-10起实际显示位移由`collision_layout`按当前可见集合派生（取代2026-10-05固定锚点规则）；`frame_export` 冻结时间与媒体图后独立解码合成，输出原画布尺寸。其余边界见 [ADR0047](../adr/0047-editorial-speakers-range-and-frame-snapshots.md)。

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
| 样式/动效 | `style_recipe` `style_resolution` `scoped_preset` `scoped_style` `effect_dsl` `motion_library` `art_direction` | VisualStyleRecipe（参数化）→ 双渲染器一致呈现；独立样式库窗口已在2026-10-31源码候选退役 |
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

（2026-10-10 起：下段“固定120秒”已改为每批一个请求窗口，仍在任务开始时一次算定并由拆分/重试共用；请求准备不再逐条重建。见[计划](../exec-plans/active/2026-10-10-polish-total-timeout-root-cause.md)。以下为 10 月 6 日 r4 的记录。）普通Studio当前词库文字复核使用固定120秒共享预算，在本地场景、别名和请求准备之前起算；没有正常UI可调等待选项。r4首个真实请求在本地准备已用10.218秒后获得约109.8秒余量，最终total_timeout、完整回答与成功终态均未收到，57cue全部回退。这不是固定扣10秒清理、idle超时或可选schema错误；修改外层审计等待或视觉创作的ai_design_*设置不延长该文字预算。见[实际超时分析](../../archive/source-relocation-cleanup-20261116/README.md)。

r4第二次正常Studio文字复核使用UI保存/启用的r57词库、Grok4.7官方CLI和v13协议，一次实际请求完成57cue、0fallback、无JSON repair；没有新ASR、断句或联网核验。仍有9cue待审、2处stu→Stew建议因缺独立本地支持被保护器拒绝、AI采纳0，不能称全部质量通过或准确率提升。云端与可见Save按钮保存副本两个阶段通过；原审计整体passed=false仅发生于后续尝试点击当前隐藏的导出目录按钮，未提交导出。分阶段结论与原失败分别保留，见[真实复核分阶段签收](../../archive/source-relocation-cleanup-20261116/README.md)。

零建议是有效预览结果，无差异可应用；回执仅留在dialog，普通Save不会自动写glossary_review_jobs，验收也没有注入generation_metadata或重盖旧recognition状态。有勾选差异并应用时才通过BatchReplaceTextCommand写入回执。此次普通保存保持全部57cue正文、时间、身份、已有words和50份ASR证据，只有副本序列化/UI状态可变化；见[逐cue连续性](../../archive/source-relocation-cleanup-20261116/README.md)。历史完成页没有恢复原RunOptions，不显示原任务失败重试按钮；这些边界不因验收脚本变成产品能力。

后续同一完整r4包的独立delivery-only正常入口117检查通过、provider0，覆盖原真实57cue/exactref、四格式各57条、15–28秒范围的13秒1920×1080/60fps生产MP4，以及保存和人工位置保护；见[独立交付结果](../../archive/source-relocation-cleanup-20261116/README.md)。它证明该保存正文的交付链，不把第二次复核的隐藏导出控件失败改成整体通过，也不重跑或修复原冷Home的云端断句。

## 2026-10-17 视频转场效果（推移模糊、甩镜、缩放模糊、闪白、色散故障、拉伸）

白话：同轨两个片段之间的接缝，除了原来的交叉溶解，还能选六种效果；预览（暂停、拖动、播放）和成片用同一份代码画，画面一致。片段首尾仍是淡入淡出，音频仍是恒定功率交叉淡化。决定与兼容约定见 [ADR 0130](../adr/0130-video-transition-looks-shared-painter-and-look-field.md)。

**数据**：视频接缝记录可选 `look: {id, direction?, intensity}`（`intensity` 0.5–1.5；方向：推移/甩镜 `left/right/up/down` 表示画面移动方向，闪白 `white/black`，拉伸 `horizontal/vertical`），`type` 仍是 `cross_dissolve`；交叉溶解不存 `look`。`studio_state['default_video_transition_look']` 是「应用默认转场」（Ctrl+D、工具栏菜单）用的效果。`normalize_look` 是唯一的校验入口：不认识的 id 读作 None（按溶解播放），`set_transition` 不传 `look` 时保留已有值（包括不认识的），所以改时长不会丢效果。`reconcile_transitions` 本来就用 `dict(item, …)` 保留未知字段，剪切/移动后 `look` 跟着后代片段走。

**取样**：`transition_windows` 对带 `look` 的接缝给两侧各一个 `curve='look'` 的包络（前段 `out`、后段 `in`，不再有溶解的 `hold`）。`transition_effect(envelopes, t)` 返回 `IDENTITY_FX` 同结构的字典：`opacity`、`dx/dy`（画面宽高的比例）、`sx/sy`（以层中心缩放）、`blur_x/blur_y`（方向模糊长度，画面比例）、`zoom_blur`、`rgb_split`、`glitch` + `seed`、`tint` + `tint_alpha`。推移与甩镜两段一起移动一个画面（三次 / 五次缓动），模糊长度跟速度成正比；缩放模糊与拉伸在接缝前加速放大、之后从放大收回，中点前后约 6% 时长短暂叠化；闪白与色散在中点直接切换，被全白 / 故障盖住。所有效果在前段开始、后段结束时都是恒等，转场窗口外不改变任何层。`transition_gain` 现在等于 `transition_effect(...)['opacity']`，对旧包络结果不变。`transition_fx_active(fx)` 判断除透明度外是否有变化。

**画法**：`playback/transition_looks.paint_with_effects(painter, size, image, local, matrix, fx, opacity=, mode=)` 是唯一的 Qt 画法。只有位移 / 缩放时直接画；有模糊或着色时先把层按画布原尺寸画进透明缓冲，再用面积平均（`QImage.scaled` 平滑缩放 = 盒式滤波；绘制时直接缩小是双线性采样，画面移动会闪）缩小：方向模糊沿运动方向“每 3 个画布像素一个缓冲像素”，缩放模糊两个方向按拖影长度缩小（最多 4 倍）；短于 2 像素的拖影不画。再在缓冲上叠画（方向模糊最多 4 份，缩放模糊最多 32 份，间距约一个缓冲像素），超过 4 份时用 16 位缓冲按 1/n 精确平均（不能用画笔透明度：只有 8 位，且 Qt 的 Plus 先截断再乘透明度），4 份以内 8 位已准确；着色用 SourceAtop 只染该层，最后放大画回画布并沿用层透明度与混合模式。色散与横条错位在源图上用 numpy 处理，横条种子是“转场 ID + 每 40 ms 一档的工程时间”，所以暂停、拖动、导出同一时刻画法相同。

**三处调用**：`studio_video_flow._multitrack_preview_layers` 每个播放头刻度取样，层上带 `transition_fx`（无效果时为 None）；`VideoCompositionScene._render_composition`（暂停 / 拖动）与 `VideoCompositionWorker`（播放，`transition_fx` 进签名，有效果时不走 GPU 直通）在 `transition_fx` 非空时改用 `paint_with_effects`；`video_export.compose_video` 每帧用同一取样，`paint_layer(..., fx)`。转场期间两段都由合成器解码叠画，沿用原来 `transition_active` → `_composes_base` 的规则。导出路线不变：有视频转场就逐帧合成。

**界面**：视频工具页「转场」框（`studio_transition_ui.create_inspector`）在视频接缝上显示七张效果卡片（卡片画面由 `transition_looks.sample_frames` + `compose_pair` 用同一画法生成，悬停或选中时循环播放；名称在图片下方单独一行）、方向按钮（只显示该效果可用的方向）、强度滑杆（停下 250 ms 后提交）、类型、作用端、时长、「设为默认」、「删除转场」。换效果时保留仍然适用的方向和强度。卡片、方向、强度、时长各是一步撤销；撤销 / 重做后面板通过 `undo_stack.indexChanged` → `refresh_properties` 跟着刷新，不切换工具页。默认值区（折叠）多了「视频效果」下拉框，标题显示当前默认效果。时间轴工具栏「转场」→「视频」多了「应用转场效果」子菜单。时间轴上的转场框挪到片段行底部（片段名称在顶部，后一段的名称正好从接缝开始），带效果的接缝框里画一个小图形（箭头 / 双箭头 / 圆环 / 实心圆 / 错位横线），交叉溶解仍是叉。

**检查**：`tests/test_video_transition_looks.py`（14 项，含 FFmpeg 实际导出推移 / 闪白 / 溶解的接缝帧）；真实窗口 `scripts/verify_video_transition_looks_headed.py --output tmp/<新目录> [--theme warm] [--no-export]`（私有桌面、隔离数据、生成的红 / 蓝素材）：Ctrl+D、点卡片、方向、强度、撤销重做、七种效果三个时刻的预览画面、mpv 实际画面、默认效果、播放经过接缝的合成耗时、保存重开、窄窗口、卡片名称不与图片重叠，以及每种效果预览与生产导出同一时刻的画面对照。没做：单帧“保存当前帧”不画转场（交叉溶解也一样，此前就有）；macOS；打包版。

## 2026-10-23 工具面板与组件：柔和填色（动效 A、AI B、视频 C、剪辑 B+A+C、顶栏 B）

**外观归属**：`design/soft_qss.py` 的 `build_soft_studio_qss` 拼在 `build_studio_qss` 最后（Studio 页），`build_soft_popup_qss` 拼在页面和 `build_secondary_surface_qss`（弹出层 / 对话框）最后。颜色全部由 `soft_tokens(theme)` 从主题色推导（填色、悬停、卡片、胶囊、禁用），没有按主题名的分支。下拉箭头、勾选、开关、滑块圆钮是写到 `%TEMP%\2byteasr-qss-icons` 的 SVG。

**组件**：`design/soft_widgets.py` 只包已有控件、不换控件——`CaptionField`（说明在框里的下拉 / 输入框）、`UnitField`（轴字母与单位在框里的数值框，`sample` 给出必须完整显示的最宽数值）、`SegmentedControl`（绑定原下拉框：点选 = 设索引 + 发 `activated`；放不下时显示原下拉框；按钮跟随下拉框自己的启用状态，自身不整体禁用）、`FoldCard`（标题行带摘要的折叠卡）、`WrapLayout`（放不下就换行的按钮行，`by_minimum` 按最小宽度判断）、`SoftTrack`（顶栏分组轨道，成员全隐藏时自己隐藏）。所以流程代码、测试、新手教学读写的仍是原来的 `page.ai_model`、`page.video_position_x`、`page.video_fit_mode` 等对象。下拉列表要 `QStyledItemDelegate`（`StudioComboBox`、`soft_popup`）才认 `::item` 圆角与选中色。

**面板**：AI 是三张编号卡（服务 / 描述 / 生成并应用）；视频是片段胶囊 + 「运动」卡（`video_inspector_widgets.VideoPositionPad` 拖圆点改位置，松手才提交一步撤销）+ 折叠的「透明度与叠加」「绿幕抠像」「默认转场」，摘要由 `_refresh_video_summaries` 更新；动效是阶段条 + 整齐效果网格 + 参数卡 + 底栏（范围 + 应用）；剪辑是「找值得剪的片段 | 压缩口播停顿」两个工具页签、「数据」「分析」两张卡，候选卡只在卡面放分数、标题、时间和“为什么值得剪”，其余进「详情」。

**顶栏**：命令按导航 / 视图 / 工具 / 导出四条轨道排列，`_studio_toolbar_collapse_order` 与收起规则不变；`studio_project_flow._fit_studio_toolbar` 量宽度前先让每条轨道重新计算（切换界面语言后轨道缓存的是旧宽度）。

**检查**：`scripts/verify_studio_panels_headed.py --output tmp/<新目录> [--theme sand,grape] [--langs en,ru]`（私有桌面、隔离数据、样例工程）：截整窗、顶栏和六个分页全长，视频分页选中片段与全部展开，剪辑分页两张示例候选与停顿页，并记录长语言下比文字窄的按钮、旋转 / 锚点数值框的可用宽度。工作台不随界面缩放，所以用英文 / 俄文代替 120% 检查。没做：打包版。

## 2026-10-24：字幕变换在视频分页，样式页范围置顶，动效预览底色随主题

白话：字幕和视频片段在同一个地方移动。选中一条字幕时，「视频」分页显示这条字幕的「位置与变换」卡；选中视频片段时显示原来的片段卡片。样式分页不再有这块，最上面是「应用到」。动效预览和视频分页小画面的底色由主题算出，浅色主题不再是藏青。

**归属**：`caption_style/caption_transform_panel.CaptionTransformPanel` 现在是 `FoldCard`，由 `studio_workspace._video_transform_panel` 建在片段胶囊下面，仍挂在 `page.caption_transform_panel`；画布拖动（`studio_canvas_edit`）、选框测量（`selection_geometry`）、选中字幕（`studio_cue_controller.select_cue`）照旧通过它提交 `caption_layer_transform.transform_command`，数据与撤销不变。片段卡片（锁定行、转场、运动、透明度与叠加、绿幕抠像、默认转场）放进 `page.video_clip_controls` 一个容器。`studio_video_flow._sync_video_tab_selection` 决定显示哪一边：有选中的视频片段 → 片段卡片；否则有选中的字幕 → 字幕卡，胶囊图标换成字幕、文字为“原文/译文 · 字幕开头”或“原文 · N 条字幕”；都没有 → 片段卡片的空状态。卡片刷新（`refresh`）与片段刷新（`_refresh_video_transform_panel`）结束时都调用它；两种选择本来就互斥（选片段清字幕选择，选字幕清片段选择）。`select_cue` 不再把视频分页切回样式分页。

**小画面**：`video_inspector_widgets.VideoPositionPad` 增加 `on_press`、提示与无障碍名称参数；字幕卡用它驱动自己的位置 X / Y（百分比 = 工程 PlayRes），按下开一个合并令牌、松开收回，整次拖动是一步撤销。

**底色**：`design/soft_qss.preview_stage(theme)` 返回上下两色：深色主题 = 视频色混入 22% 强调色 → 视频色；浅色主题 = 在面板色到视频色之间找最浅、混入 18% 强调色后白字对比度仍不低于 4.5:1 的色调 → 再混入 35% 视频色。`MotionSample`（本条预览、效果小卡、更多预设窗口）用它生成样式表，并实现 `refresh_theme_palette`（切换主题时可见的立即刷新，其余在下次显示时刷新）；`VideoPositionPad` 每次绘制时读取。

**检查**：`tests/test_caption_transform_video_tab.py`；真实窗口 `scripts/verify_studio_panels_headed.py`（场景里加了：样式分页第一行是「应用到」且没有变换卡、视频分页显示字幕卡、经窗口拖小画面圆点移动字幕且一步撤销、撤销还原、本条预览与效果小卡顶部像素等于主题底色）。


## 2026-10-30：异常字幕范围恢复

最终日常c91ecebf增加一次任务级恢复入口，沿用现有工作台范围识别与方案面板；完成页的待恢复范围也进入同一入口。语言取所属工程/任务快照，主页后来切为意大利语不会改变原英语范围。默认本地Qwen3-ASR/对齐/关闭文字复核；本地模型或环境未就绪时保留正常结果和具体范围，显示可操作说明，不自动下载、上传或循环换模型。用户可明确另选已有方案，接受回执记录实际backend/model。

局部替换使用现有工程时间映射和稳定cue身份，保留范围外正文、译文、说话人、剪辑与样式。范围内按时间相交保留通用外观；旧正文/译文与覆盖记录可恢复，不按旧行号继承中文。新增正文的翻译按稳定ID及源文摘要写回；说话人由音频区间支持，歧义保留待确认身份。接受选择、说话人恢复缓存及旧证据失效随撤销/重做和保存一起更新。实际范围入口、初轮0f冻结187项、最终原入口98项及397条真实新增中文已验证，完整235前驱与恢复副本保留。[计划与实际证据](../exec-plans/completed/2026-10-30-local-language-recovery.md)。

最终源语言重放守门：每范围requested_language优先，兼容旧任务identity/工程字段及语言别名。工程重开和缓存命中均拒用其他源语言的接受选择，失效选择归档且保留正常范围；真实工程/PCM离线en397/it0/auto0，无新增ASR/网络，相关60项通过。c91最终实包双语16项与原入口98项通过；0f的187项为初轮完整生成证据，生成/对齐/UI代码编译一致，不冒充最终重新跑全片。

## 2026-10-31：本轮日常的编辑、入口及审核规则


本轮日常覆盖旧“确认后继续跟随”定义：Enter、小键盘Enter、Shift+R和确认保存成功后结束编辑会话并关闭；有改字时经现有磁盘保存回调，失败绑定原目标和全文，重试不重复写入撤销步骤。E刚打开且焦点仍在时间轴/字幕列表时，确认键也优先归编辑会话处理。关闭后的旧跟随回调不再显示编辑器，提交按键持有到释放，避免串入审核快捷键。Ctrl+S保留单独手动保存语义。浮窗仍不占视频布局。

首页入口保留在原左侧StudioEntryCard内部底部，颜色、圆角和QSS祖先关系不变；StudioEntryPin把整个左卡固定在首页视口内，原位置用同宽槽保留列宽，不向主布局增加底栏。左卡按剩余视口高度分配封面和完整最近工程行。完成条按缩放后的子控件实测高度布局，整块AI入口走同一action，移除逐类查看。SpringDialog只让最新可见对话框拥有输入拦截权，包括异步显示的AI设置窗口；隐藏时移除所有权。Windows完整客户区同时拥有NC激活绘制，保留resize/Snap能力，不通过切全屏修饰边框。实际部署状态见PROJECT_STATE，本轮完整证据见[计划](../exec-plans/completed/2026-10-31-daily-regressions.md)。



<!-- audio-endpoint-cold-20261107:start -->
2026-11-07。AudioProcessBridge每个新端点的首个同步ACK期限为10秒，容纳Qt首次设备枚举；收到实际ACK后切换为3秒普通控制期限。期限按发送时间计算，定时检查不延长。进程退出/断管仍立即进入失败，三次有限恢复、显式重试、真实PCM就绪与会话/端点代次校验保持。该实现已进入0.9.6 R9正式包，原入口与两站公开回执见当前状态。
<!-- audio-endpoint-cold-20261107:end -->

## 2026-11-10 联合日常的菜单与字幕布局

当前固定源码位于tmp/vm-ui-merge-20261110/product。Studio AI入口由studio_ai_menu按范围集中组装，RichMenuAction保留既有QAction信号与键盘行为。任务按钮仍读取统一SubtitleTask状态，未读提示以用户打开面板的时间为界。主页工具提示过滤限定在主页所属控件树，下载卡片在显示前完成父子归属。

字幕布局合流保留当前日常的文本强调和resolved layout。caption_ink_layout与LIVE共用字体、行距、字形及强调路径。SceneRasterizer保留预热、有界缓存、手动拖动和单图复用，同时按当前集合施加临时位移，场景身份包含避让开关。静态导出按位移变化拆分时段，复用原来源cue、导出事务和持久像素缓存。完整高级与ASS保留原动效时钟、字体身份及行布局。

同包与原入口均有375项窗口及40次字幕导出检查。[源码、检查与边界](../../releases/daily-vm-ui-joint-20261110/README.zh-CN.md)。


## 2026-11-10 ????????

??????CaptionEditorPanel??????????????????????UTF-16???????Shift+C?????????????c???C??????????????????????????????????????WrapLayout????????????????????????????????????????????????

??????[????](../exec-plans/completed/2026-11-10-vm2-caption-card-merge.md)?


## 2026-11-13 校对组合与原媒体试听

视觉以稳定字幕owner分组，TextTarget保留字段/语言/轨道身份；默认审核只保留有依据的内容与数据异常。原声归现有音频图按需解码，不使用16k识别输入。见[决定](../adr/2026-11-13-proofread-groups-policy-and-original-audio.md)及[计划](../exec-plans/completed/2026-11-13-proofread-integrity.md)。


## 2026-11-13 样式与校对界面接续

当前日常的工坊、术语抽屉、校对与样式行为以完整固定源码为准，共享源码已有工作保留。外观五行沿用原样式字段及撤销；重点选用随包Heavy，正文保留Medium；窄窗命令与抽屉工具及输入按可用空间换行。完整分工和限制见[本轮交付](../../releases/daily-vm2-cumulative-20261113/README.zh-CN.md)。


## 2026-11-13 说话人默认详情与头像

SpeakerManagerDialog刷新后只在没有选择时打开首位，保持原任务和撤销；SpeakerTile长标题与统计使用既有ElidedLabel，头像在行内保留方形空间。工程、识别与settings格式没有改变。[本轮来源及检查](../../releases/daily-vm2-ui-polish-20261113/README.zh-CN.md)。

## 2026-11-14 英语断句与音量

本轮独立源码在 `tmp/studio-en-audio-20261114/source`。英语默认单条40可见字符、每行40、最多两行；单条上限不乘行数。`segmentation_profiles`、`english_refine_constraints`与`sentence_refine`共享计数、完整词边界及真实样式宽度，合法AI结果保留，超限keep定向重试一次后只补救失败范围。缺少词时间时工作线程只请求受影响字幕的现有局部对齐；不可用则保持时间、如实写回排版状态。译文通道使用译文语言，不把原语词时间当译文发声时间。原文不改写，字号和自定义样式不重置。

`gain_control`提供带符号dB数值、水平滑杆、0刻线与精粗调；`timeline_track_gain`只在波形音量线/手柄命中时接管垂直拖动，临时试听不写工程，松手一次撤销，Esc取消。`studio_track_gain`继续拥有轨道增益，试听以差值更新以保留片段增益。

工程总增益单独储存在`studio_state.project_gain_db`。预览浮点混音与音视频导出的共享图同时消费；监听百分比仍只在设备端。`playback/project_loudness`冻结总增益前的导出总线，后台流式BS.1770综合响度与真峰值；`project_loudness_panel`负责状态、缓存、取消和安全匹配。已有分析任务所有权负责页面关闭后的进程/线程清理。见[响度边界决策](../adr/2026-11-14-project-loudness-baseline.md)与[验收计划](../exec-plans/completed/2026-11-14-english-track-loudness.md)。


## 2026-11-16 AI失败补救日常

任务源行activity保留分阶段ai_escalation_round结果；成功救回只移除对应批次回退，独立阶段错误保留。普通详情显示思考等级、救回和仍失败数量，原始记录继续可查。


2026-11-21。斷句按相容字幕及其時間證據組成範圍，通過語義及版本校驗再走撤銷命令。正式保存會讀回核對已套用字幕。兔白的檔案工具與任務跟進使用生效權限，完整聊天另供捲動、複製及歷史展示。 [實測](../../releases/daily-sentence-bunny-recovery-20261121/README.zh-CN.md)


## 2026-11-21 字幕审核和说话人事务

语义边界和本地回退按稳定来源和字词证据关联当前字幕，问题状态随工程保存。当前说话人合并提交一次，游戏声分类保留身份，工程版本变化或对话框关闭会放弃排队中的拖放。 [诊断及验证](../../releases/daily-subtitle-evidence-20261121/README.zh-CN.md)


## 2026-11-21 编辑身份与延迟操作

断句收到候选后可核对说话人别名，并用当下字幕重新校验纯编辑身份变更。其他输入变动留具体冲突和当前范围重试入口。说话人窗口请求关闭即作废排队拖放，退场动画仍正常播放。 [验收](../../releases/daily-combined-recovery-20261121/README.zh-CN.md)
