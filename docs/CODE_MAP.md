<!-- daily-vm2-tutorial-fit-20261127:start -->
2026-11-27。教學視窗按主視窗尺寸調整的邏輯在 `app/tutorial_centre.py`。首頁工作台封面即時排版由 `app/home_studio_entry.py` 處理。 [實測](../releases/daily-vm2-tutorial-fit-20261127/README.zh-CN.md)
<!-- daily-vm2-tutorial-fit-20261127:end -->

<!-- daily-vm2-bunny-scenes-20261127:start -->
2026-11-27。兔白的場景、進度提示和下一步建議在 `app/bunny_scenes.py`。AI 實際批次進度由 `glossary/glossary_proofread.py` 提供。按鈕晃動的圓角繪製在 `design/bunny_button_fx.py`。 [實測](../releases/daily-vm2-bunny-scenes-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-scenes-20261127:end -->

<!-- daily-vm2-tutorial-questions-20261127:start -->
2026-11-27。新手教學的問題卡與搜尋位於 `app/tutorial_centre.py`。四堂新課位於 `app/tutorial_basics.py`，由 `app/tutorial_chapters.py` 登錄。視窗驗收使用 `scripts/verify_tutorial_centre.py`。 [實測、來源與回退](../releases/daily-vm2-tutorial-questions-20261127/README.zh-CN.md)
<!-- daily-vm2-tutorial-questions-20261127:end -->

<!-- daily-vm2-bunny-cursor-motion-20261127:start -->
2026-11-27。兔白的共用動畫計時在 `design/frame_clock.py`。追逐及懸掛在 `app/bunny_errands.py`，氣泡換行在 `app/bunny_head_bubble.py`。正常視窗驗收使用 `scripts/verify_bunny_delivery.py`。 [實測、來源與回退](../releases/daily-vm2-bunny-cursor-motion-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-cursor-motion-20261127:end -->

<!-- daily-vm2-bunny-pounce-20261127:start -->
2026-11-27。兔白的待機小動作、游標取樣和撲跳在 `twobyteasr/app/bunny_errands.py`。[實測、來源與回退](../releases/daily-vm2-bunny-pounce-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-pounce-20261127:end -->

<!-- daily-vm2-grouping-cache-20261127:start -->
2026-11-27。中文断句词性缓存位于 `subtitle_rules/word_tags.py`，由边界质量和句法证据共用。短字符串清理由 `subtitle_rules/text_rules.py` 缓存。 [實測、來源與回退](../releases/daily-vm2-grouping-cache-20261127/README.zh-CN.md)
<!-- daily-vm2-grouping-cache-20261127:end -->

<!-- daily-vm2-bunny-card-nap-20261127:start -->
2026-11-27。`app/bunny_errands.py` 依工坊、工程庫與工作台編輯頁安排卡片互動或側欄休息。`app/bunny_puck.py` 更新角色尺寸及腳下座標。正常 Windows 驗收沿用 scripts/verify_bunny_delivery.py。[實測](../releases/daily-vm2-bunny-card-nap-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-card-nap-20261127:end -->

<!-- daily-vm2-bunny-buttons-20261127:start -->
2026-11-27。兔白的走動與工作切換由 app/bunny_errands.py 管理。app/bunny_overlay.py 繪製飛行道具與火花，design/bunny_button_fx.py 繪製受力的按鈕且保留原點擊位置。正常 Windows 驗收沿用 scripts/verify_bunny_delivery.py。[實測](../releases/daily-vm2-bunny-buttons-20261127/README.zh-CN.md)
<!-- daily-vm2-bunny-buttons-20261127:end -->

<!-- daily-vm2-bunny-resident-20261126:start -->
2026-11-26。首頁先由 app/ui.py 啟用常駐大兔白。app/bunny_chat.py 管理收展，app/bunny_puck.py 管理拖放，app/bunny_errands.py 在可見控件上播放四種閒置動作。正常視窗驗收從 scripts/verify_bunny_delivery.py 進入。 [視窗實測](../releases/daily-vm2-bunny-resident-20261126/README.zh-CN.md)
<!-- daily-vm2-bunny-resident-20261126:end -->

<!-- daily-vm2-bunny-task-guidance-20261122:start -->
2026-11-22。兔白的摘要、子任務和可見控件指引由 `bunny_context.py`、`bunny_subtasks.py`、`bunny_pointing.py` 負責，從 `bunny_chat.py` 串接。正常 Windows 入口驗收使用 `verify_bunny_pointing_headed.py`。 [實測、來源與回退](../releases/daily-vm2-bunny-task-guidance-20261122/README.zh-CN.md)
<!-- daily-vm2-bunny-task-guidance-20261122:end -->

<!-- vm2-home-layout-20261117:start -->
2026-11-17。首页双栏分配入口为app/ui.py，左卡跟随完整右卡底部在home_studio_entry.StudioEntryPin；大窗口名称/说明/图标增长在ui_recognition.RecognitionPlanWidget及RecognitionRoleCard。正常入口矩阵在acceptance/home_plan_zoom_audit.py。
<!-- vm2-home-layout-20261117:end -->

<!-- vm2-bunny-harness-p2-resume-20261117:start -->
2026-11-17。兔白第二阶段入口审计在acceptance/bunny_harness_p2_audit.py，保存image-ready、after-image-paste、mixed及每次drop清单；经verify_editor_background.py显式开关运行。当前完整运行源码按sources/CURRENT.json定位。
<!-- vm2-bunny-harness-p2-resume-20261117:end -->

<!-- playhead-center-20261117:start -->
2026-11-17。持续准星入口在studio/studio_workspace.py，偏好在subtitle_navigation.py，逐次跟随在studio_playback_flow.py，水合恢复在projects/studio_project_controller.py。正常三次启动验收为scripts/verify_playhead_center.py与acceptance/playhead_center_audit.py。
<!-- playhead-center-20261117:end -->

<!-- vm2-ultra-preflight-20261117:start -->
2026-11-17。Ultra 预检在 moss_firered_pipeline.check_runtime；后端统一解析在 recognition/asr.selected_qwen_aligner_backend。包内验收在 acceptance/ultra_preflight_audit.py，经 vm2_model_settings_audit 的显式开关进入。
<!-- vm2-ultra-preflight-20261117:end -->

<!-- vm2-universal-control-20261117:start -->
2026-11-17。兔白通用控件操作由app/bunny_ui_control.py实现，结果和工程入口由bunny_nav_tools.py实现；Tool.variant按调用分级，确认绑定不重复的控件编号，bunny_permissions保持读取开关。正常窗口验收为acceptance/bunny_universal_audit.py，经editor_background显式开关运行。
<!-- vm2-universal-control-20261117:end -->

<!-- vm2-bunny-persona-vision-20261117:start -->
2026-11-17。兔白個性在app/bunny_persona.py及bunny_lore.py，貼圖/情緒狀態與工程同步在app/bunny_chat.py，圖片解析與JPEG縮放在app/bunny_vision.py，聊天預算在providers/provider_input_budget.py；正常窗口專項在acceptance/bunny_persona_picture_audit.py，經既有editor_background顯式開關運行。
<!-- vm2-bunny-persona-vision-20261117:end -->

<!-- export-reveal-20261116:start -->
2026-11-16。导出完成页「在文件夹中显示」由exports/studio_export_ui.py调用system/file_manager.py；Windows原生定位失败后回退打开父目录。acceptance/export_reveal_audit.py沿theme-loading显式开关验收，生产入口默认不运行。
<!-- export-reveal-20261116:end -->

<!-- vm2-tutorial-centre-20261116:start -->
2026-11-16。新手教学从app/ui.py的_show_tutorial_menu进入app/tutorial_centre.py；目录与独立步骤在tutorial_chapters.py，旧三章与覆盖层在home_tour.py。newbie_tasks.py在现有onboarding/state里记录实际任务。示范工程由sample_project.py生成，术语临时库按唯一ID删除，兔白stand_in不调用AI且不保存聊天。正常入口验收为scripts/verify_tutorial_centre.py和acceptance/tutorial_centre_audit.py。完整源码仍以sources/CURRENT.json为准。
<!-- vm2-tutorial-centre-20261116:end -->

<!-- vm2-bunny-vision-20261116:start -->
2026-11-16。当前完整源码以sources/CURRENT.json为准。本批看图在app/bunny_vision.py，权限/单次图片消息在app/bunny_permissions.py及bunny_chat.py；用户改动存储在app/user_overlay.py、运行与脚本API在user_overlay_runtime.py、管理页在application_settings_ui.py。工作台入口在studio/studio_bunny_entry.py，校对卡片在studio/review_strip_widgets.py、studio_review_ui.py及studio_cards.py。正常窗口验收在acceptance/bunny_vision_overlay_audit.py。
<!-- vm2-bunny-vision-20261116:end -->

## 2026-11-16 兔白字幕工具、步骤引导与工程聊天

app/bunny_subtitle_tools.py拥有断句偏好、体检、文字修改、配方和费用读取；bunny_chat.py拥有步骤、建议、操作记录与按工程聊天，bunny_memory.py存储本机资料。验收在acceptance/bunny_round4_audit.py，经现有editor_background显式入口运行。[完整来源与实测](../releases/daily-vm2-bunny-round4-20261116/README.zh-CN.md)。

## 2026-11-15 兔白记忆与知识库、AI补救和动效窄面板

app/bunny_memory.py管理本机习惯和手动知识库；bunny_permissions.py守记忆与收费确认；bunny_tools.py新增记忆、AI断句和完成页重试入口；application_settings_ui.py提供查看和清理；bunny_chat.py控制发送范围与思考文字。caption_style/motion_timeline_ui.py优先保留秒数，motion_inspector_ui.py让参数卡换行，motion_controls_ui.py将状态说明放入滚动区以保留完整效果卡。

## 2026-11-15 保存弹窗更紧凑，推荐改为贴纸

projects/save_changes_dialog.py拥有并排兔白/问题、三项紧凑按钮与透明鼠标的推荐贴纸；design/candy_prompt_qss.py提供主题和紧凑尺寸。保存结果接口、ProjectDirtyGuard及恢复策略未改，正常窗口沿verify_theme_loading.py的candy_prompt_audit验收。完整源码见sources/CURRENT.json。

## 2026-11-15 兔白工具、权限与撤销

app/bunny_tools.py注册有界工具和撤销身份，bunny_permissions.py解释三档权限和两项读取开关，bunny_chat.py管理请求轮次、上下文确认及费用隐私说明；application_settings_ui.py提供兔白权限页；bunny_lookup.py提供有界摘要。acceptance/bunny_agent_audit.py在正常editor_background显式开关下验收。完整来源见sources/CURRENT.json。

## 2026-11-15 动效时间线与兔白

2026-11-15。caption_style/motion_timeline_ui.py拥有阶段/把手/播放头，motion_inspector_ui.py保持短窗可滚动参数与三列卡片；app/bunny_manual.py与bunny_lore.py提供固定操作知识，bunny_puck.py使用角色矩形mask覆盖层。projects/project_dirty_guard.py清理明确丢弃工程的恢复点；studio/studio_ai_menu.py接既有I/O区间入口。正常窗口新增检查由acceptance/motion_timeline_audit.py在verify_editor_background.py的显式开关下运行；兔白沿verify_bunny_delivery.py。完整源码以sources/CURRENT.json为准。

## 2026-11-15 候选与逐视频交付

以下模块路径相对sources/CURRENT.json所列完整源码：studio/caption_editor.py管理目标、F/A/D/E/S和正文撤销；caption_editor_panel.py拥有当前高亮与固定两行提示；shortcut_registry.py退役旧绑定。recognition/service.py发布可靠media_delivered并缓存已合并视频；app/background_recognition.py展示任务条，app/ui.py保持应用级worker和回调身份。正常入口验收scripts/verify_editor_background.py；详细边界见本次交付说明。

<!-- vm2-prompts-map-20261115:start -->
2026-11-15：保存选择在projects/save_changes_dialog.py，恢复选择在project_recovery_dialog.py及studio_project_controller.py；默认策略在app/application_settings.py。辅助窗框在app/candy_chrome.py与candy_prompt.py，样式在design/candy_*_qss.py；实际窗口验收在acceptance/candy_prompt_audit.py与现有兔白/任务/用量审计。实际完整源码以sources/CURRENT.json为准。
<!-- vm2-prompts-map-20261115:end -->

<!-- vm2-app-events-20261115:start -->
2026-11-15。design/app_events.py统一长期应用监听，theme_manager/hover_hints/popup_corners/i18n_widgets与Studio加载、工程库和关闭路径按事件类型注册/退役；native_loading_cover与工坊拖动沿同一入口。acceptance/theme_loading_audit.py的显式共享事件检查负责正常Windows语言/主题/工程往返，tests/test_app_events.py负责顺序、消费、移除和销毁边界。
<!-- vm2-app-events-20261115:end -->

<!-- model-loading-daily-20261115:start -->
2026-11-15。独立累计来源由CURRENT定位。ModelListReveal持有占位/构造/揭示代次；model_picker_cards与model_workshop持有控件父级。model_status_cache显式区分progress_callback与最终callback；alignment_readiness按各家族依赖就绪独立检查，保留Ultra最终选择门。theme_scopes/ui_zoom一次应用QSS；support_bundle与studio_loading保留上一异常尾部、操作ID和阶段名；波形/封面按项恢复。[使用、来源与回退](../releases/daily-model-loading-project-stability-20261115/README.zh-CN.md)。
<!-- model-loading-daily-20261115:end -->

<!-- vm2-volume-icons-code-20261115:start -->
2026-11-15。timeline/track_gain_mixer.py与studio/gain_fader.py、gain_scale.py管理多轨调音台；timeline/studio_track_gain.py统一一次命令。studio/project_loudness_panel.py三步响度，toolbar_audio_buttons.py绘制工具栏，design/app_icons.py接主题图标；app/ask_bunny_button.py接首页独立入口。正常窗口验收scripts/verify_english_track_loudness.py与acceptance/english_track_loudness_audit.py；完整来源由sources/CURRENT.json定位。
<!-- vm2-volume-icons-code-20261115:end -->

<!-- vm2-caption-press-code-20261114:start -->
2026-11-14。studio/canvas_caption_press.py管理画面按住的命中、暂停、选取和转送；studio_video_canvas.py接鼠标，caption_editor.py保留双击原行为；selection_geometry.py保留捕获期间的有效测量。正常入口验收scripts/verify_caption_press.py及acceptance/caption_press_audit.py。完整实际源码由sources/CURRENT.json定位。
<!-- vm2-caption-press-code-20261114:end -->

<!-- vm2-bunny-moves-code-20261114:start -->
2026-11-14。兔白动作在design/bunny_moves.py与bunny_mascot.py；聊天反应/声音在app/bunny_chat.py、tour_mascot.py；独立载体物理在bunny_puck.py；确认动作白名单在bunny_actions.py；配置摘要在bunny_lookup.py。正常窗口入口scripts/verify_bunny_delivery.py与acceptance/bunny_chat_audit.py。实际完整来源由sources/CURRENT.json及本轮source-location.json定位。
<!-- vm2-bunny-moves-code-20261114:end -->

<!-- vm2-usage-code-20261114:start -->
2026-11-14。用量日历在studio/usage_dialog.py；配色在design/usage_dialog_qss.py，接入design/studio_theme.py。providers/usage_ledger.py仅新增可选task_label；studio/studio_translation_dialog.py传工程名。正常窗口入口scripts/verify_usage_dialog.py及acceptance/usage_dialog_audit.py。完整来源与当前入口由sources/CURRENT.json定位。
<!-- vm2-usage-code-20261114:end -->

## 2026-11-14 字幕浮层、候选与视频链接

本轮完整源码为tmp/editor-download-20261114/source；以sources/CURRENT.json核对实际入口。布局与坐标在studio/caption_editor_window.py、caption_editor_panel.py；绑定/候选/定向替换在caption_editor.py，注册与作用域在shortcut_registry.py、studio_ui.py；完整标记模式在subtitle_rules/review_suggestions.py与studio_review_ui.py。视频链接窗口与队列在app/link_download_controller.py、link_download_dialog.py。正常入口验收scripts/verify_editor_download.py；完整切割继续verify_caption_caret_split.py。[实际检查与限制](../releases/daily-editor-candidates-link-20261114/README.zh-CN.md)。

## 2026-11-14 问问兔白

完整源码在本轮交付的source-location.json指向的独立Git来源；以下路径相对该来源。app/bunny_chat.py管理两种视图与线程，bunny_persona.py解析受限回复，bunny_lore.py/bunny_howto.py检索帮助，bunny_lookup.py限定最近任务摘要，feature_search.py提供稳定登记键，tour_mascot.py绘制文字/配音。正常窗口入口为scripts/verify_bunny_delivery.py与acceptance/bunny_chat_audit.py。

## 2026-11-14 英语断句与工程音量

当前本轮源码为`tmp/studio-en-audio-20261114/source`，以sources/CURRENT.json核对实际日常。英语策略、保真和宽度校验在subtitle_rules/segmentation_profiles.py、english_refine_constraints.py及sentence_refine.py；工作台与译文接线在studio/studio_sentence_refine_ui.py、translation_sentence_refine.py，单事务写回在timeline/sentence_refine_command.py。轨道数值/水平滑杆在studio/gain_control.py，垂直增益线在timeline_track_gain.py；总增益/计量在playback/project_loudness.py，面板在studio/project_loudness_panel.py，预览与导出复用audio_graph.py和exports/audio_export.py。正常入口验收脚本为scripts/verify_english_track_loudness.py。

<!-- proofread-integrity-20261113:start -->
2026-11-13。校对双语组合、原声试听与默认内容审核已进入本机原2ByteASR.exe日常。原译文共用一组和原声，控件主题/窄窗访问恢复；默认不再提供纯标点或无依据扩写，字数/行数/拆条退出审核，真实问题与历史保留。完整前驱可回退。原片客观对照、实际输出、同包及原入口窗口/生产压制已验；主观听感、旧282版本、其它物理DPI/硬件和云端语义质量仍有未验条件。[使用、根因、检查与回退](../releases/daily-proofread-integrity-20261113/README.zh-CN.md)。
<!-- proofread-integrity-20261113:end -->

<!-- workshop-columns-20261113:start -->
2026-11-13。模型工坊已去掉按窗口宽度额外放大，100%与主页共用同一比例，120/150%也跟随用户选择；原有列对齐、列表边缘和滚动后新行同步保留。源码8245项窗口与54项回归通过，2项前驱同失败分列；完整候选16991项及原入口1497项窗口和生产字幕压制通过，已换入原2ByteASR.exe。其它硬件、物理多屏/DPI与耐久未新增保证。[使用、源码与回退](../releases/daily-workshop-scale-20261113/README.zh-CN.md)。工坊布局和图标在local_models/model_workshop.py；比例归属在app/ui_zoom.py，工坊已移除ui_zoom_factor宽度放大；胶囊测量在design/ui_widgets.py，验收在acceptance/workshop_columns_audit.py。
<!-- workshop-columns-20261113:end -->

<!-- vm2-ui-20261112:start -->
2026-11-12：本轮完整已验收来源见最新日常source-location.json。更新窗口在app/update_dialog.py，完成页在app/completion_widgets.py与app/ui.py；阅读列表和操作位置在studio/studio_workspace.py、studio_cue_table.py，待确认数在studio_review_ui.py，范围与外观在caption_style/studio_style_widgets.py、studio_style_controller.py。正常窗口统一入口为scripts/verify_vm2_ui_delivery.py。
<!-- vm2-ui-20261112:end -->

## 2026-11-12 日语工程修订

本机当前实现根为sources/daily-japanese-workspace-20261112；当前字幕胶囊/起止按钮在同一源的subtitle_navigation.py、studio_workspace.py、studio_toolbar_layout.py和design/studio_qss.py，验收入口verify_timeline_cue_pill.py。与日语修订已合流原入口，见[使用与逐文件差异](../releases/daily-japanese-cue-pill-20261112/README.zh-CN.md)。

一次15秒定位仍从studio/subtitle_navigation.py进入；固定分组菜单在studio_workspace.py，紧凑组行和命中在studio_timeline.py，原译共同组门在caption_style/subtitle_visibility.py。已有识别校对导入位于glossary/recognition_review_import.py，纯身份校验在subtitle_rules/proofread_identity.py；跨人邻文校对在glossary/translation_review.py，译文依赖在subtitle_translation.py与projects/project_open_preparation.py。Qwen生成诊断在qwen_asr_worker.py/recognition/qwen_generation.py，局部参考在reference_projection.py，日语裁决在japanese_correction.py。正常窗口入口scripts/verify_japanese_workspace.py，真实PCM复核verify_qwen_generation_evidence.py，试听导出export_japanese_quality_samples.py；详细位置见[计划](exec-plans/active/2026-11-12-japanese-quality-and-studio.md)。

## 2026-11-11 时间线选中居中与起止快捷键

导航目标、偏好、组合键/IME守门在studio/subtitle_navigation.py；实际按钮与信号接线在studio_workspace.py，统一seek与播放跟随在studio_playback_flow.py，选择身份与键盘列表在studio_cue_controller.py。首尾留白与缓存跟随在studio_timeline.py和timeline_feedback.py；注册/设置在shortcut_registry.py，E身份与帮助在studio_canvas_edit.py、caption_editor.py和caption_editor_panel.py。实际入口验收为scripts/verify_subtitle_navigation.py及acceptance/subtitle_navigation_audit.py。


## 2026-11-10 字幕学习的明确确认

本轮实现基于实际日常固定来源，源码位于主仓库tmp/glossary-confirmation-20261110/source，分支codex/glossary-confirmation-20261110。studio_cue_controller经studio_glossary_autosave只采集候选，glossary_learning管理状态，learning_review_ui提供明确入库，subtitle_core与terminology持有正式写入和读取门。旧提示/替换/裁决与studio_qc也遵守确认资格。[实现与验收](exec-plans/completed/2026-11-10-glossary-confirmation.md)。

## 2026-11-09 字幕任务进度与 AI 断句

Studio 三入口接线在 studio/studio_sentence_refine_ui.py。解析与候选编号在 subtitle_rules/sentence_refine_contract.py，范围、窗口、质量和时间映射在 sentence_refine_ranges.py，调用和修复预算在 sentence_refine.py。单事务写回在 timeline/sentence_refine_command.py。共享任务状态、界面生命周期和虚拟表格分别在 studio_task_progress.py、studio_subtitle_tasks.py 与 studio_task_panel.py。重新识别位于 studio_reasr.py、studio_media_flow.py，宿主事件守门在 app/ui.py。真实窗口脚本为 scripts/verify_subtitle_tasks_headed.py。

## 2026-11-09 导出、区间人物、标点和检查计数

本轮实际修改根为tmp/issue-remediation-20261109/source。以下路径相对该根。

- 导出数据边界与进程所有权在exports/subtitle_snapshot.py、subtitle_export_task.py、subtitle_export_process.py，格式与读回在studio_subtitle_export.py。
- 区间接纳与结果键在recognition/range_recognition.py，UI版本守门在studio/studio_range_recognition.py，撤销事务在timeline/range_replace.py。
- 自动空人物判断在projects/range_speakers.py，可撤销整理在timeline/speaker_cleanup.py，正常入口在studio/studio_speaker_manager.py。
- 原译显示策略在subtitle_rules/punctuation_style.py，列表与人物预览、ASS和语言层复用该策略。
- 当前问题身份、缓存和计数在subtitle_rules/current_issues.py，扫描与版本守门在studio/studio_review_ui.py。
- 正常窗口同包入口为scripts/verify_subtitle_reliability.py，原始回执与限制见本轮完成计划。

<!-- caption-caret-split-20261108:start -->
## 2026-11-08 浮窗光标切割源码候选

代码位于 tmp/caret-split-20261108/source。studio/caption_editor.py 和 caption_editor_panel.py 拥有浮窗入口及键盘，caption_split_editor.py 拥有暂存、导航和重放，timeline/caret_split.py 拥有精确文字与时间规划。studio_cue_table.py 与 studio_timeline.py 更新局部行和索引，projects/studio_save.py 守住快照边界。[源码、使用及验收](../releases/source-caption-caret-split-20261108/README.zh-CN.md)。
<!-- caption-caret-split-20261108:end -->

# 程式碼地圖：我要改這個功能，該去哪裡？

<!-- studio-edit-save-20261107:start -->
## 2026-11-07 0.9.6实际来源中的提交、保存与波形

以下路径相对固定源码tmp/release-096/source/twobyteasr。编辑事务在studio/caption_editor.py与studio_canvas_edit.py。正式请求在projects/studio_save.py，后台所有权在projects/persistence_queue.py，恢复调度在studio/studio_ui.py与projects/autosave_deadline.py，稳定数据和编码缓存在projects/studio_revisions.py、frozen_json_text.py、studio_project.py。多进程阶段在diagnostics/save_trace.py与system/resident_worker.py。波形覆盖在studio/waveform_tiles.py、studio_timeline.py。验收在acceptance/edit_save_audit.py与waveform_stability_audit.py，经scripts/verify_edit_save.py启动。具体文件名以固定源搜索为准。[最终构建与边界](../releases/daily-studio-edit-save-r7-20261107/README.zh-CN.md)。
<!-- studio-edit-save-20261107:end -->

<!-- glossary-search-stability-20261108:start -->
## 2026-11-08 术语词条搜索与卡片布局

本轮源码根在共享仓库下 tmp/glossary-stability-20261108/source。以下模块路径相对其 twobyteasr/，脚本路径相对源码根。正常入口为 app/ui.py 的 MainWindow._manage_terms、glossary/term_library_ui.py 的 TermLibraryPage._ensure_library。搜索/数据缓存/模型更新在 glossary/main_ui_glossary.py；稳定宽度预算与卡片布局在 glossary/glossary_term_cards.py。实际窗口验收为 scripts/verify_glossary_search_stability.py 和 acceptance/glossary_search_stability_audit.py。[当前入口与全部检查](../releases/daily-glossary-search-20261108/README.zh-CN.md)。
<!-- glossary-search-stability-20261108:end -->

<!-- studio-search-lag-20261107:start -->
## 2026-11-07：独立源码的搜索/替换与保存热点

固定检出位于tmp/studio-lag-20261107/source；本节模块路径相对该目录。文字地址和目标读回：studio/subtitle_text_targets.py；精确内容键与不可变数据：studio/text_search_snapshot.py；分批和取消：studio/cooperative_find.py；正则进程：studio/regex_search_job.py；界面/替换：studio/studio_find_replace.py、text_preview_list.py、text_target_widgets.py；术语与状态：glossary/translation_terms.py、subtitle_rules/subtitle_translation.py；保存：projects/studio_revisions.py、studio_save.py、studio_project.py、frozen_json_text.py；GC：playback/playback_gc_budget.py；收尾：studio/studio_ui.py、studio_video_canvas.py；汇总：diagnostics/text_work.py。[交付与剩余项](../releases/source-studio-search-lag-20261107/README.zh-CN.md)。
<!-- studio-search-lag-20261107:end -->


<!-- cloud-preview-integrity-20261105:start -->
## 2026-11-05：字幕预算与预览完整性

本轮固定源在 `tmp/cloud-grouping-preview-20261105/current-source`，以下是该目录内路径。请求策略：`providers/subtitle_request_policy.py`；设置/持久化：`providers/endpoint_editor_ui.py`、`storage/settings.py`、`app/ui.py`；冻结与HTTP边界：`asr_provider_snapshot.py`、`ai_providers.py`、`llm_adapter.py`、`asr_http_transport.py`、`provider_stream.py`；断句与来源缓存：`subtitle_rules/grouping.py`、`segmentation.py`、`recognition/cache.py`。首次播放器/主轨序列：`studio_video_canvas.py`、`studio_media_drop.py`、`playback/studio_mpv.py`。画布守门：`studio/canvas_visibility.py`、`selection_geometry.py`、`studio_position_overlay.py`、`studio_advanced_flow.py`、`rendering/caption_scene.py`。[调用链、验收与交付](exec-plans/completed/2026-11-05-cloud-grouping-preview-integrity.md)。
<!-- cloud-preview-integrity-20261105:end -->

<!-- daily-glossary-playback-20261105:start -->
## 2026-11-05：合流日常的固定来源

当前本机日常固定在tmp/daily-glossary-playback-20261105/source的codex/daily-glossary-playback-20261105，产品ddc0c3ba；共享根脏树/index未作构建来源。术语原子批量核心在subtitle_core.py，筛选/统计在glossary/main_ui_glossary.py和glossary_term_cards.py；颜色编辑与缓存仍沿R7对应模块。与0.9.4的冲突解法在studio/studio_timeline.py，四个新增原译/复制像素场景在test_timeline_selection_paint_budget.py。整包、原入口、负记录和完整前驱见[完成计划](exec-plans/completed/2026-11-05-daily-glossary-playback.md)。
<!-- daily-glossary-playback-20261105:end -->

<!-- glossary-playback-20261105:start -->
## 2026-11-05：候选播放回退与无过渡取色

固定修订源仍在`tmp/glossary-colors-20261104/source`，产品235bf713。选择反馈：`studio/studio_timeline.py`；像素契约：`caption_style/effect_paints.py`、`rendering/advanced_live_renderer.py`、`caption_disk_cache.py`、`caption_scene.py`、`live_layer_cache.py`、`advanced_preview.py`。编辑器准备/复用/生命周期：`caption_style/studio_fill_editors.py`、`studio_style_controller.py`、`studio_style_panel.py`；独立样式与缩放：`design/theme_manager.py`、`app/ui_zoom.py`；模态GC与事件热路径：`playback/playback_gc_budget.py`、`studio/studio_ui.py`。验证：`scripts/verify_studio_interactions.py`、`acceptance/studio_interactions_audit.py`及`tests/test_timeline_selection_paint_budget.py`。[交付及限制](exec-plans/completed/2026-11-04-glossary-playback-regression.md)。
<!-- glossary-playback-20261105:end -->

<!-- studio-edit-integrity-20261104:start -->
本轮代码位于`tmp/studio-edit-integrity-20261104/source`；以下路径相对该检出。
2026-11-04字幕完整性源码：对象剪贴板`studio/caption_clipboard.py`，副本与来源`timeline/caption_copy_command.py`，删除`timeline/studio_commands.py`、`caption_translation_splice.py`；译文批量清空`studio/studio_translation_edit.py`。译文库草稿/整库删除`glossary/translation_terms_ui.py`，严格导入/去重/冲突`translation_terms_import.py`；中文自检`recognition/startup_selftest.py`，完成提示`app/completion_dialog.py`。[约定与证据](exec-plans/completed/2026-11-04-studio-edit-integrity.md)。
<!-- studio-edit-integrity-20261104:end -->

<!-- glossary-colors-20261104:start -->
## 2026-11-04：术语筛选、整库确认与所有效果取色

本轮固定开发源在tmp/glossary-colors-20261104/source，最终产品提交5dc0d618，独立候选不覆盖共享脏树。术语数据/统计/筛选：glossary/main_ui_glossary.py与glossary_term_cards.py；共享原子确认：subtitle_core.confirm_reference_terms。工具完整图文与换行：studio/tool_tab_bar.py、studio_workspace.py、studio_ui.py。公共取色布局：caption_style/studio_fill_editors.py、design/fill_picker.py；实际吸管：design/color_picker.py。笔刷数据与范围提交：caption_style/effect_paints.py、style_recipe.py、studio_style_controller.py、visual_snapshot.py；Qt/Remotion：studio_helpers.py、rendering/advanced_live_renderer.py、advanced_renderer.py、advanced_preview.py和renderer/src/components/EffectPaint.tsx。正常窗口与几何验收：scripts/verify_glossary_colors_headed.py、acceptance/glossary_colors_audit.py、inspector_layout_audit.py。[完成记录](exec-plans/completed/2026-11-04-glossary-colors.md)。
<!-- glossary-colors-20261104:end -->

<!-- studio-interactions-20261104:start -->
2026-11-04：本轮独立候选固定源码在 `tmp/studio-interactions-20261104/source`，冻结输入在其 `tmp/build-r5/source`。资产目录：`studio/media_pool_view.py`、`studio_media_pool_ui.py`、`timeline/studio_media_commands.py`、`projects/studio_runtime_state.py`/`studio_revisions.py`；源归属与宿主退休：`studio/studio_source_monitor.py`；绘制：`studio/studio_timeline.py`/`waveform_tiles.py`；页面尺度：`studio/studio_ui.py`；校对：`glossary/glossary_proofread.py`、`subtitle_rules/qc_process.py`/`studio_review_ui.py`；统一颜色与像素：`caption_style/studio_style_controller.py`/`studio_fill_editors.py`/`studio_style_widgets.py`、`design/fill_picker.py`、`studio/studio_helpers.py`。正常窗口验收：`scripts/verify_studio_interactions.py` 与 `acceptance/studio_interactions_audit.py`，按钮读屏：`acceptance/button_feedback_probe.py`。[对应根因和检查](../releases/candidate-studio-interactions-20261104/README.zh-CN.md)。
<!-- studio-interactions-20261104:end -->

<!-- joint-cards-fill-map-20261103:start -->
## 2026-11-03：词卡、填充与取色

术语词卡：twobyteasr/glossary/main_ui_glossary.py、glossary_term_cards.py。填充工作台：twobyteasr/caption_style/studio_fill_editors.py、design/fill_picker.py。新旧取色会话：design/color_picker.py。验收入口：scripts/verify_glossary_input_headed.py、verify_fill_editor_headed.py、verify_terms_color_export_headed.py。
<!-- joint-cards-fill-map-20261103:end -->

<!-- lecture-overlap-fidelity-20261031:start -->
2026-10-31日常产品 `8073a97d` / GUI `58c3eba4`，固定源 `tmp/lecture-overlap-fidelity-20261031/build-r1/source`。`subtitle_rules/subtitle_fidelity.py` 以累计最大终点建立连续段、为包含/链式重叠重建估算显示时间；`subtitle_core.TIMING_LOGIC_VERSION` 仅使最终时间缓存失效。`acceptance/fidelity_report_audit.py` 与 `quick_start.py --fidelity-report-audit` 提供禁止网络的包内原报告回放。[验证与回退](../releases/daily-lecture-fidelity-20261031/README.zh-CN.md)。
<!-- lecture-overlap-fidelity-20261031:end -->

<!-- style-font-daily-20261031:start -->
前驱记录：已由本页顶部字幕保真日常接替，以下保留当时验证。
2026-10-31当前日常固定产品7dc06853、GUIbbd6157d，固定源`tmp/style-font-daily-20261031/build-r1/source`，工作源仍为`tmp/style-bilingual-motion-20261031/source`。字体中文前缀/真实字形在`caption_style/font_picker_preview.py`与`studio_font_combo.py`；语言宽度在`studio_style_widgets.CompactLayerComboBox`，字号/字距与字形两行在`studio_style_controller.py`。`acceptance/font_picker_audit.py`与`studio_acceptance_audit.py`提供受隔离条件限制的冻结检查，runner支持EXE及原启动器。[构建、实际验证和回退](../releases/daily-style-font-20261031/README.zh-CN.md)。
<!-- style-font-daily-20261031:end -->

<!-- studio-range-surface-20261031:start -->
2026-10-31源码候选：`recognition/range_recognition.py`与`recognition_input.py`拥有局部任务身份命名/写回，`timeline/range_replace.py`将名册和名称纳入撤销，`studio/studio_range_recognition.py`刷新真实名册。`app/ui.py.nativeEvent`补派既有`window_native_frame`的NCPAINT/NCACTIVATE；`design/main_ui_dialogs.py`/`surface_qss.py`管理圆角背景；`studio/recognition_role_rows.RecognitionCardHeader`按真实样式框测标题行；`studio_timeline.py`撤销旧异步需求。固定源码在`tmp/studio-four-fixes-20261031/source`，原入口未替换。[交付](../releases/source-studio-surface-range-20261031/README.zh-CN.md)。
<!-- studio-range-surface-20261031:end -->

<!-- font-picker-20261031:start -->
2026-10-31字体/预设源码候选在`tmp/style-bilingual-motion-20261031/source`，不以共享旧源码或原EXE代替。`caption_style/font_picker_preview.py`持有经过文件/字体面核对的实际glyph、覆盖与有界缓存；`studio_font_combo.py`负责收起绘制、可见项分批、查询与已提交字体。`studio_style_controller.py`只在fontPicked提交，数值草稿读取committed_family；同文件放置预设在数量说明上方。`studio_style_widgets.py`保留完整预设值但以名称/小状态点绘制，`design/combo_popup.py`允许字体弹出列表扩宽。真实窗口验证在`acceptance/font_picker_audit.py`与`verify_style_bilingual_motion_headed.py --font-picker`。[截图、数据与源码备份](../releases/source-style-bilingual-motion-20261031/README.zh-CN.md)。
<!-- font-picker-20261031:end -->

<!-- editor-bilingual-20261031:start -->
2026-10-31当前产品固定源`tmp/editor-bilingual-20261031/build-r1/source`，工作源同任务`source`，最终载荷由build-r2生成；产品61e95b88/GUI087bf191。`studio/caption_editor.py`管理候选环、整草稿代称和语言绑定；`caption_editor_panel.py`让快捷键按完整组流排，`caption_editor_window.py`按实际宽度求高度，面板用Preferred允许增长。`studio_canvas_edit.py`设置通用E默认暂停/译文优先，`studio_cue_controller.py`阻止旧列表水合覆盖跟随窗。两个选项由`app/application_settings*.py`同一写入器持久化。`projects/project_recovery_inspection.py`由`studio_readiness.py`现有读取线程调用，`studio_project_controller.py`签名校验后复用，正常恢复策略保留。[交付](../releases/daily-editor-bilingual-20261031/README.zh-CN.md)。
<!-- editor-bilingual-20261031:end -->

<!-- daily-regressions-20261031:start -->
前驱记录：由本页顶部087bf191接替；候选Shift+S与单点人称规则由本轮新要求作废。
2026-10-31当前日常：固定产品ab66ff98，工作源`tmp/daily-regressions-20261031/source`，冻结源同任务`build-r3/source`，最终包由r4生成。`studio/caption_editor.py`拥有成功写盘后关闭、失败重试和时间轴焦点确认键；`design/main_ui_dialogs.py`管理最新可见SpringDialog输入权；`app/home_studio_entry.py`仅固定原左卡和预算，不新增底栏或改按钮样式；`app/completion_todo.py`负责完成条实测布局和整区入口，`app/window_native_frame.py`负责完整客户区NC绘制。`recognition/cue_evidence_slice.py`、`asr_source_evidence.py`处理完整receipt/数字/真实来源；`subtitle_rules/review_evidence_policy.py`共享弱证据分类，`current_issues.py`与`recognition/current_review.py`各自按明确单位统计；`diagnosis_checks.py`/`diagnosis_catalog.py`区分本次实际事件。[交付与限制](../releases/daily-regressions-20261031/README.zh-CN.md)。
<!-- daily-regressions-20261031:end -->

<!-- home-timeline-float-20261031:start -->
前驱记录：由本页顶部111dc327接替；旧“确认后继续跟随”已被本轮要求作废。
2026-10-31当前日常：固定源`tmp/ui-floating-editor-20261030/build-r1/source`（fac41a1c），源库`codex/ui-floating-editor-20261030`。`studio/caption_editor_window.py`以首字幕轨道上缘锚定底部非模态窗；`caption_editor.py`拥有跟随/稳定锁定、统一提交与手动保存令牌；`projects/studio_project_controller.py`按提交结果继续真正写盘，成功恢复跟随、失败保留原对象。首页预算、共同媒体形状、暂停手动视口及Python启动修订位置详见[交付](../releases/daily-floating-editor-20261031/README.zh-CN.md)。
<!-- home-timeline-float-20261031:end -->

<!-- editor-runtime-tail-20261030:start -->
本轮修复在独立[源码](../archive/source-relocation-cleanup-20261116/README.md)及固定构建输入，不覆盖共享工作区。改字入口在studio/caption_editor.py、studio_timeline.py、studio_translation_edit.py；保存控制在projects/studio_project_controller.py；真实边缘在studio/media_clip_geometry.py；视图范围在timeline_feedback.py；Python启动链在system/python_startup.py，角色修复入口在app/runtime_repair_dialog.py。详见[候选说明](../releases/candidate-editor-runtime-tail-20261030/README.zh-CN.md)。
<!-- editor-runtime-tail-20261030:end -->

<!-- caption-editor-a-20261030:start -->
2026-10-30 A编辑器：当前日常源码在 `tmp/caption-editor-a-20261030/source` / `codex/caption-editor-a-20261030`，不以共享旧工作区代替。`studio/caption_editor_panel.py` 管布局/候选控件，`caption_editor.py` 管绑定草稿和正文/候选键盘分流，`studio_workspace.py` 放置视频下方布局行，`studio_canvas_edit.py` 管显示/主题，`studio_cards.py` 保留IME输入控件。
<!-- caption-editor-a-20261030:end -->


<!-- timeline-operations-20261030:start -->
2026-10-30 时间轴交互：studio/timeline_feedback.py拥有媒体预切/真实切口、边缘与I/O动态层；timeline/media_edit_time.py负责目标素材帧网格与范围交叉；studio_timeline.py负责坐标、视图和事件；studio_clip_edit.py负责几何预览及真实分割事务。studio_project_controller.py与studio_ui._capture_studio_state恢复/保存manual/fit窗口。路径相对[当前固定源码](../archive/source-relocation-cleanup-20261116/README.md)，共享工作区/index未重置。[完整决定](adr/2026-10-30-timeline-edit-feedback.md)。
<!-- timeline-operations-20261030:end -->

2026-10-30 SRT 匯入：`projects/subtitle_import.py` 解析來源/說話人/語言並分配UUID；`timeline/subtitle_import_command.py` 新增或限定替換單軌；所有工作台入口經 `studio/studio_media_flow.py`。伴隨元資料由 `exports/subtitle_metadata.py`、`exports/srt_codec.py` 定義，Studio輸出在 `studio_subtitle_export.py`、識別原始輸出在 `subtitle_rules/output.py`；軌道標籤編輯在 `studio/subtitle_track_metadata.py`。

最後整理：2026-10-15，對應程式碼按功能分資料夾之後的位置；同日晚上補上從 `app/ui.py` 拆出去的模組（端點編輯器、首次設定對話框、視窗外框等）。每一項先寫「從哪裡開始」，再寫「一起看、不能漏」。整體結構見 [架構導覽](../ARCHITECTURE.md)，每個資料夾放什麼見 [套件地圖](../twobyteasr/README.md)。

**找不到舊檔名時**：檔名大多沒變，只是搬了資料夾，直接用檔名搜尋即可。完整的「舊位置 → 新位置」在 [模組搬移對照表](MODULE_MOVES.md)；手上有按舊路徑寫的程式或 patch，可用 `python -X utf8 scripts/module_moves.py rewrite <檔案…>` 自動改成新路徑。

下文路徑都省略開頭的 `twobyteasr/`，除非是倉庫根目錄的檔案。

2026-10-29 GIF 動畫素材（開發源碼）：解碼與有界透明幀緩存 `media/animated_gif.py`；入口 `media/media_service.py`、`studio/studio_media_flow.py`、`studio/studio_media_pool_ui.py`；副軌進程 `playback/video_decode_worker.py`，逐幀導出 `exports/export_media.py` / `video_export.py`。沿用既有 `MediaAsset` / `VideoClip` 與工程時鐘，不使用獨立動畫播放器。導出借用生命週期看 `exports/studio_export_ui.py` 的 `release_preview` / `_receive_run_event`；窗口客戶區看 `app/window_constraints.native_windowpos`。

---

## 首頁、進度頁、完成頁、新手教學

- **链接下载（2026-10-26，开发源码）**：入口与队列窗口在 app/link_download_controller.py、link_download_dialog.py；下载/轨道/原稿在 media/link_*.py；事务在 projects/link_import.py，来源时间在 timeline/link_timing.py。复用既有媒体 ingest、原文/译文和文本工具；操作与验证范围见[链接下载](link-download.zh-CN.md)。

**從這裡開始**：`app/ui.py` 的 `MainWindow`。

- 首頁：`MainWindow._settings_page`（名稱是歷史遺留，實際就是首頁，外層是 `settings_scroll`）。首頁上的區塊：「現在先做什麼」卡片 `app/onboarding.py`（`build_card`、`NextStepCard`）、工作台入口卡 `app/home_studio_entry.py`、快速選擇列與其他首頁元件 `app/home_widgets.py`（可收合面板 `CollapsibleFrame`、選擇媒體的卡片 `MediaPickCard`、拖放檔案時的遮罩 `DropOverlay`）、辨識方案三張角色卡 `app/ui_recognition.py`。底部按鈕在 `MainWindow._action_bar`。
- 視窗外框：標題列與最小化／最大化／關閉按鈕 `app/window_chrome_widgets.py` 的 `WindowTitleBar`（拖曳還原的規則在 `app/window_constraints.py`）；主視窗裡的對話框容器（變暗背景、卡片顯示在視窗內）是 `app/modal_host_widgets.py` 的 `ModalHost`。
- 進度頁：`MainWindow._progress_page`，元件在 `app/progress_widgets.py`（執行紀錄的捲動 `append_log_html_keep_left` 也在這裡），資料整理在 `app/progress_model.py`，事件文字在 `app/recognition_status_text.py`。辨識在背景執行緒 `app/pipeline_worker.py` 的 `PipelineWorker` 裡跑，它呼叫 `recognition/service.run_media_queue`。
- 完成頁：`MainWindow._result_page`，元件在 `app/completion_widgets.py`；摘要 `app/completion_summary.py`，完成頁的字幕匯出 `exports/completion_export.py`，重試 `app/completion_retry.py` + `completion_retry_ui.py`。任務結束跳出的提示卡是 `app/completion_dialog.py` 的 `CompletionDialog`，內容由 `app/ui.py` 的 `_completion_notification_spec` 決定。
- 「排查原因」（2026-10-23）：已知問題清單 `recognition/diagnosis_catalog.py`（新的用戶回報查明後在這裡加一條），本地檢查 `recognition/run_diagnosis.py` + `diagnosis_checks.py`，給 AI 的精簡報告與提示詞 `recognition/diagnosis_prompt.py`，視窗 `app/run_diagnosis_dialog.py`；完成頁結果卡上的 `CompletionDiagnosisHint`（`app/completion_widgets.py`），識別歷史詳情的「排查原因」。真實視窗檢查 `scripts/verify_run_diagnosis_headed.py`。
- 新手教學：`MainWindow._start_home_tour()` → `app/home_tour.py` 的 `start_home_tour` / `GuidedTour`，步驟在 `tutorial_steps(window)`（2026-10-22 起只有一套：識別方案對比窗口是 `quick_setup.QuickSetupDialog(compare=True)`，經 `ui._choose_plan_in_tutorial`；2026-10-24 起它是第一步，窗口上方選影片主要語言，按語言換時間軸模型的規則在 `quick_setup.plan_backends`，套用到首頁在 `ui._apply_spoken_language`；工作台的 C / B / Shift+Q·W / T 四步與其動畫在 `tutorial_steps` 的 `studio_steps` 與 `tour_motion` 的 `razor` / `merge_tool` / `ripple` / `add_cue`；AI 設定窗口裡的步驟帶 `host`；以前分「基礎」與「進階」兩段）；首頁「沒連 AI 就鎖住」在 `MainWindow._apply_ai_feature_gate`，判斷與「測試連接」記錄在 `providers/ai_connection_record.py`；示範工程由 `app/sample_project.py` 產生。氣泡裡的動畫 2026-10-21 起由 `app/tour_motion.py` 依目前主題現畫（`SCENES` 裡的每個名稱一段：首頁、進階與「API Key 是什麼？」圖解），沒有對應場景的名稱才退回 `assets/onboarding/tutorial/*.webp`（來源 `assets/onboarding/source/tutorial.html`）。「API Key 是什麼？」圖解視窗是 `app/api_key_explainer.py`。一次性小提示是 `app/teach_hints.py`。
- 首次設定：`app/quick_setup.py`（簡易；2026-10-21 起雲端 MOSS Pro + FireRedASR2 排第一並預設選中，沒有可用 NVIDIA 顯示卡時時間軸改 Qwen3 對齊，見 `cloud_timeline`）與 `app/guided_setup_dialog.py` 的 `GuidedSetupDialog`（自訂，每個角色與模型）。何時跳出、選完之後怎麼儲存的流程留在 `app/ui.py`：`_offer_first_run_setup` → `_open_quick_setup`／`_open_guided_setup` → `_apply_setup_choice`（經 `persist_asr_configuration` 儲存）；選完後是否接著新手教學看 `_after_quick_setup`，雲端方案的時間軸模型在教學結束後由 `_start_first_run_downloads` 開始下載。

**一起看**：頁面切換在 `MainWindow._switch_page` / `_page_changed`；介面文字要能翻譯（見下方「介面翻譯」）；樣式來自 `design/`。

**不能漏**：首頁在程式裡處處叫 settings（`_return_to_settings` 也是回首頁）。改完要在真實視窗看（`scripts/verify_onboarding_headed.py`、`scripts/verify_tour_motion_headed.py`），offscreen 測試不能證明畫面正確。

## 打開工作台、工作台的畫面

**從這裡開始**：`studio/README.md`。所有入口都走 `app/ui.py` 的 `MainWindow.open_studio_project` → `_open_subtitle_studio` → `studio/studio_ui.SubtitleStudioPage`；有工程路徑時再呼叫 `studio/studio_project_flow.open_project` → `projects/studio_project_controller.StudioProjectController.open_project_entry`。

**一起看**：工程庫畫面是 `studio/studio_hub.py`（`StudioHubMixin`）；開啟後等待首幀的流程在 `studio/studio_readiness.py`。

## 新增或修改辨識模型

本機模型牽涉的地方很多，缺一處就會出現「工坊看得到但跑不起來」：

1. **模型檔與校驗**：倉庫根目錄 `dependencies.lock.json` 的 `models`（下載路徑、必要檔案、SHA-256）。
2. **工坊卡片與排序**：`local_models/model_workshop.py` 的 `MODELS`、`CANONICAL_MODEL_ORDER`；說明文字在 `local_models/model_task_metadata.py`、`model_evaluation_metadata.py`；卡片與首頁的語言徽章在 `local_models/model_languages.py`（每個模型六種語言的支援程度與官方來源，新模型要加一筆，`tests/test_model_language_badges.py` 會檢查）。
3. **使用者可選的後端與設定鍵**：`app/ui.py` 的 `persist_asr_configuration`（後端 ID 白名單）、`ASR_API_PRESETS`；預設值在 `storage/settings.py` 的 `DEFAULT_SETTINGS["models"]`。
4. **實際執行**：根目錄新增 `<名稱>_worker.py`；在 `recognition/asr.py` 加啟動函式（參考 `_transcribe_firered_worker`），用 `asr._run_isolated_asr_worker` 管理逾時與取消。需要獨立 Python 環境時，在 `system/runtime_registry.py` 的 `RUNTIME_ROLES` 登記。
5. **方案與語言**：`recognition/recognition_plans.py`（使用者可選方案）、`recognition/recognition_choices.py`（這台電腦能不能用）、`subtitle_rules/language_rules.py` 的 `MODEL_LANGUAGE_ROLES`。
6. **打包**：`packaging/2byteasr_main.spec` 的 worker 複製清單（根目錄與 `workers/` 兩處）。

**不能漏**：worker 在自己的 Python 環境執行，只能 import `twobyteasr` 根目錄那幾個標準函式庫模組（`model_integrity`、`read_only_weights` 等）；用 `model_integrity.verify_model_files` 先驗檔再載入。

## 新增雲端辨識或文字 AI 供應商

- **雲端語音辨識**：新增一個像 `providers/mosi_asr.py` 的模組（送出、輪詢、把回應轉成列），在 `providers/cloud_api_worker.py` 的 `run` 依模型 ID 分派；需要分段或續傳時接 `providers/cloud_asr_jobs.transcribe_chunks`。結果最後轉成 `recognition/asr_schema.py` 的標準格式。
- **文字 AI（LLM）**：端點目錄在 `providers/llm_config.py` 的 `AI_SERVICE_SPECS`；呼叫介面是 `providers/ai_providers.py` 的 `AIProvider`，所有使用處透過 `provider_for_stage` 取得；HTTP 細節在 `providers/llm_adapter.py`、串流在 `provider_stream.py`、常駐排程與重試在 `provider_service.py`。
- **設定畫面**：「申請與設定 API」對話框 `providers/api_setup_dialog.py`，每家供應商要填什麼在 `providers/api_setup_catalog.py`，連線測試在 `providers/cloud_api_test.py`；圖文教學在 `docs/api-setup/`；2026-10-18 起對話框一步一頁，步驟由 `api_setup_catalog.walkthrough` 產生（每家的短名、時間與費用、手動斷好的步驟文字、官網截圖記錄都在同一檔，截圖檔在 `assets/api-setup/`，重截用 `scripts/capture_api_setup_shots.mjs`），「充值」一步仍可用 `app/guide_steps.py` 的 `topup_step` 查。首頁「AI 智能斷句設定」裡每個階段的端點編輯器是 `providers/endpoint_editor_ui.py` 的 `EndpointEditor`；首頁的 AI 卡是 `app/home_ai_widgets.py` 的 `HomeAiCard`（「內容與術語」的毛玻璃 `FrostOverlay` 也在這裡），AI 設定窗口左欄的引導卡與連上後的成功卡片是 `app/ai_settings_widgets.py` 的 `AiGuidePanel`，狀態判斷在 `MainWindow._refresh_ai_dialog_state`（2026-10-23，分支 `claude/home-ai-card-20261022`，還沒進日常）；它的連線測試、CLI 登入與更新、模型清單都在同一檔的背景執行緒（`ProviderConnectionTester` 等），透過同檔的 `provider_for_stage` 取得客戶端。儲存仍在 `app/ui.py` 的 `persist_ai_configuration`；沒填 Key 的步驟在開始辨識時改用本地規則（`local_without_key` → `MainWindow._run_settings_snapshot`）。2026-10-21 起這些步驟在 AI 設定裡顯示關閉並鎖住（`ui.text_ai_roles_without_key` → `MainWindow._sync_ai_switches_with_keys` → `SwitchControl.set_forced_off`，`isChecked()` 仍是保存的選擇）；開始前的「開始前請確認」在 `MainWindow._confirm_run_limits` / `_run_limit_lines`，有沒有字級時間戳看 `recognition/recognition_choices.run_disclosure()['word_timing']`。
- **金鑰**：一律經 `providers/llm_config.py`（`read_secret_value`、`save_api_keys`、`read_asr_api_key`），不要自己讀環境變數或寫檔。

**不能漏**：錯誤分類目前分散在 9 處（見「還沒拆開的地方」）；新供應商請沿用最接近的一處，不要再新增一套。名稱裡的 `asr_http_transport`、`asr_provider_snapshot` 指的是「辨識任務裡的文字 AI 步驟」，不是語音辨識引擎。

## 模型下載與下載來源

**從這裡開始**：工坊的下載視窗 `local_models/model_workshop.py` 的 `ModelDownloadDialog`。它啟動 `scripts/download_models.ps1`，腳本先用 `python -m twobyteasr.download_sources` 選來源，再用 `scripts/run_repository_download.py` 呼叫 `twobyteasr/repository_download.py` 實際下載。

- 來源模式與主機：`download_sources.py` 的 `SOURCE_MODES`、`SOURCE_HOSTS`、`resolve_artifact`。
- 自動模式的順序：`repository_download.py` 的 `SOURCE_ORDER`（ModelScope → Hugging Face 官方 → 鏡像）；額外的 ModelScope 對照在 `scripts/model_download_sources.json`。
- PyPI、Python、uv 的鏡像：`scripts/runtime_sources.json`。
- 下載暫存與清理：`local_models/model_download_cache.py`；下載自檢：`local_models/model_download_diagnostic.py`。
- 模型存放位置：`runtime_paths.py` 的 `set_model_root`、`resolve_model_dir`；設定畫面 `local_models/model_root_settings.py`（「應用設定」與「存儲管理 → 更改」都走 `save_model_download_root`）。腳本收到的位置是環境變數 `2BYTEASR_MODEL_ROOT`，建資料夾用 `New-ModelDirectory`（接受磁碟根目錄）。
- 下載前的顯卡／顯存提醒：`system/vram_check.py`（各模型門檻與來源寫在檔頭），工坊 `ModelWorkshopPage._confirm_vram`，首次設定 `app/quick_setup.py`、`app/guided_setup_dialog.py`。
- macOS：`local_models/macos_model_prepare.py`。

**不能漏**：`download_sources.py`、`repository_download.py` 會在其他 Python 環境被直接執行，必須留在 `twobyteasr/` 根目錄、只用標準函式庫。

## 斷句、標點、數字

- **斷句**：`subtitle_rules/grouping.py` 的 `group_subtitles`（真正的斷句；`segmentation.group_subtitles` 只是轉接）；提示詞與批次大小在 `grouping_request.py`；斷點修補在 `segmentation.py`、`segmentation_alignment.py`；英語 `english_segmentation.py`；日語文節 `japanese_morphology.py`；過長字幕重切在 `timing.repair_overlong_cues_from_source`。工作台裡的 AI 斷句是 `subtitle_rules/sentence_refine.py` + `studio/studio_sentence_refine_ui.py`。
- **標點**：辨識時清掉標點在 `text_rules.clean_subtitle_text`；預覽、壓制與所有匯出的標點風格在 `subtitle_rules/punctuation_style.py`（`style_cues`，不改字幕原文）；工作台裡的選擇畫面 `studio/studio_punctuation.py`。
- **簡體 / 繁體**（2026-10-19）：轉換表與比對 `subtitle_rules/chinese_script.py`（`to_traditional`、`to_simplified`、`fold`、`project_script`、`for_project`；資料 `locales/zh-Hant-subtitles.json`、`zh-Hans-subtitles.json`，由 `scripts/make_zh_hant_subtitles.py` 用 OpenCC 產生）；辨識交付前轉換在 `recognition/pipeline_runtime.complete_media_run`；工作台工具列「簡繁」與可撤銷的整個工程轉換在 `studio/studio_chinese_script.py`；繁體工程的詞庫比對走 `TermResolver(..., script=...)`。見 [ADR 0132](adr/0132-traditional-chinese-subtitles-converted-at-delivery.md)。
- **數字**：`subtitle_rules/number_fidelity.py`（`format_numbers`、`preference`），由 `text_rules.normalize_chinese_numbers`、`apply_editorial_segment_rules` 與 `polishing.py` 呼叫。
- **其他文字整理**：`text_rules.normalize_output_text`、`cue_cleanup.py`（短句、懸空字合併）、`stutter_cleanup.py`、`intra_phrase_spacing.py`。

**不能漏**：這些模組多數從 `subtitle_core` `import *`，彼此有歷史循環（見「還沒拆開的地方」）；新增函式後要在 `tests/test_module_layout.py` 那類測試確認正式載入順序下仍能取得。會影響輸出的規則版本要進快取簽名（`recognition/cache.py`）。

## 詞庫、詞庫校對、批量替換

- **詞庫資料**：學到的詞存在使用者資料夾 `learned_game_terms.json`，讀寫在根目錄 `subtitle_core.py`（`add_learned_mapping` 等）；內建遊戲設定 `game_profiles.json`；參考詞表 `lexicons/`。
- **術語庫頁面（2026-10-17 改版：「我的詞庫」「線上詞庫」兩個分頁）**：版面在 `glossary/main_ui_glossary.py` 的 `TermLibraryDialog._build`；收不常用按鈕的小彈出層 `glossary/glossary_page_parts.py`（`ActionPopup`）；線上詞庫分頁 `glossary/glossary_hub_ui.py` 的 `HubPanel`；這一頁的樣式 `design/glossary_page_qss.py`。
- **術語庫頁面**：主視窗的術語庫頁外殼是 `glossary/term_library_ui.py` 的 `TermLibraryPage`（同檔還有選本批詞庫的 `GlossaryPickerDialog`），內容在 `glossary/main_ui_glossary.py`（匯入預覽 `preview_term_import`，逐行解析 `glossary/glossary_input.py`）、智慧建詞 `glossary/main_ui_smart_glossary.py` + `smart_glossary.py`、聯網更新 `glossary_skill.py` + `glossary_skill_ui.py`、完整建庫 `glossary_build.py`。
- **啟用哪些詞庫**：設定 `glossary.enabled_glossary_ids`；任務開始時由 `glossary/terminology.snapshot_glossaries` 凍結成快照，`TermResolver` 做最長匹配。
- **辨識時的替換**：`glossary/terminology.apply_to_segments`（辨識流程中跑兩次）；雲端校對拿到詞庫與證據在 `subtitle_rules/polishing.py`。
- **工作台詞庫校對**：頁面 `glossary/glossary_proofread.py` → `glossary/studio_glossary_service.preview_glossary_correction`（沿用 `polishing.call_correction_api` 與 `TermResolver`）→ `glossary/studio_glossary_review.py` 產生建議 → 套用時用 `timeline/studio_commands.BatchReplaceTextCommand`。
- **校对修改后留存与隐藏发布（2026-10-30）**：本轮日常源码在独立`codex/studio-followup-20261030`分支，工作副本为`tmp/studio-followup-20261030/source/twobyteasr/`，共享工作区未被覆盖。`glossary/proofread_retention.py`保存本轮独立留存和稳定提议身份，`proofread_decisions.py`/`BatchReplaceTextCommand`使文本与状态同事务撤销；`projects/studio_revisions.py`分离保存/呈现，`studio_ui.py`与`app/ui.py`合并隐藏页刷新。R的过滤前锚点在`studio/studio_review_ui.py`，导出只读文档快照在`projects/project_snapshot.py`。
- **校對頁的試聽／詞庫維護／批量選擇**：`playback/cue_audio_preview.py` 編譯工程音軌與完整 cue 範圍，`playback/cue_player.py` 管理可取消準備、PCM快取、暫停繼續與自然排空；`glossary/proposal_safety.py` 共用誤報守衛；`term_editing.py` / `term_editor.py` 維護真實詞庫；`proofread_batch.py` / `proofread_decisions.py` 校驗整批採用和一次可撤銷忽略。
- **批量替換**：`studio/studio_find_replace.py` 的 `replace_all`、`apply_occurrences`（同樣用 `BatchReplaceTextCommand`）；手動修改學到的詞由 `glossary/glossary_learning.py` 記錄。視窗（2026-10-21 起沒有分頁）：`FindReplaceDialog`（批量替換）、`AiCleanupDialog`（字幕列表「AI 清理」）、`GlossaryReviewDialog`（完成頁的重試與按目前詞庫重新校對），共用預覽與套用的 `_TextPreviewDialog`。

**不能漏**：替換規則目前有三代並存（見「還沒拆開的地方」）。新的替換一律接 `terminology.TermResolver`，並經可撤銷指令寫回工程。

## 字幕時間映射、Q／W、撤銷重做

**從這裡開始**：[時間軸說明](../twobyteasr/timeline/README.md)（時間單位、三種座標、換算函式、指令流程都在裡面）。

- 時間換算：`timeline/clip_time_mapper.py`、`timeline/studio_sequence_mapper.py`、`timeline/media_time.py`、`timeline/studio_edit_sequence.projected_cues`。
- 可撤銷指令：`timeline/studio_commands.py`、`studio_edit_commands.py`、`studio_clip_edit.py`；狀態交易 `projects/studio_runtime_state.py`。
- Q／W：`studio/shortcut_registry.py`（按鍵定義）→ `studio/studio_ui.py` 的 `_trim_to_playhead` → `studio/studio_cue_controller.trim_to_playhead`（字幕）或 `studio/studio_video_flow._ripple_video_to_playhead`（影片，波紋刪除）。
- 時間軸畫面與滑鼠：`studio/studio_timeline.py` 的 `WaveformTimeline`。
- 片段之間的轉場（2026-10-17 起有推移模糊、甩鏡等效果）：資料與取樣 `timeline/studio_transitions.py`（`set_transition`、`transition_windows`、`transition_effect`），唯一的畫法 `playback/transition_looks.py`（預覽、播放執行緒、導出共用），面板與選單 `studio/studio_transition_ui.py`；見 [ADR 0130](adr/0130-video-transition-looks-shared-painter-and-look-field.md)。

**不能漏**：存檔時間是整數毫秒、區間 `[start, end)`；播放位置只來自 `PlaybackClock`；吸附目前有五處實作，改吸附行為要一起看（見「還沒拆開的地方」）。

## 工程儲存、自動儲存、舊工程相容

- **資料模型與存讀**：`projects/studio_project.py` 的 `SubtitleProject`、`save_project`（先備份舊檔再原子替換）、`load_project`、`from_dict`（`PROJECT_SCHEMA_VERSION = 1`，不同版本直接拒絕）。
- **開啟、儲存、恢復的流程**：`projects/studio_project_controller.py` 的 `open_project_entry`、`save`、`_resolve_project_recovery`（自動儲存恢復的詢問）。
- **自動儲存**：`studio/studio_ui.py` 的 `_schedule_autosave` → `_autosave` → 背景執行緒；時間規則 `projects/autosave_deadline.py`；檔案位置 `studio_project.autosave_path`。
- **未儲存提醒**：`projects/project_dirty_guard.py`。
- **舊工程相容**：沒有版本遷移器，而是在載入時逐項修補：`SubtitleProject.validate`（舊單一媒體、補 V1 軌道、字型身分、說話人名稱）、`timeline/studio_edit_sequence.ensure_edit_sequence`、開啟時的 `timeline/studio_caption_timeline.ensure_independent_captions`（字幕轉成工程時間並保留來源收據）。

**不能漏**：工程格式是使用者資料契約，不要改欄位語意；有幾處會繞過工作台直接寫工程檔（詞庫校對、工程庫、辨識恢復、匹配文稿、示範工程），改存檔規則時要一起檢查。

## 軟體主題、字幕樣式、輸出渲染

- **軟體配色與介面樣式**：主題定義 `design/ui_theme.py`（`ThemeDefinition`、`THEMES`、`DEFAULT_THEME_KEY`）→ 套用 `design/theme_manager.apply_application_theme` → 各區塊 QSS 在 `design/*_qss.py`、`design/main_ui_theme.py`、`design/studio_theme.py`、`design/timeline_theme.py`；外觀選擇畫面 `design/theme_gallery.py`。工作台的柔和填色元件（說明寫在框裡的欄位、數值框、分段、摺疊卡、換行按鈕列、頂欄軌道）在 `design/soft_widgets.py`，樣式在 `design/soft_qss.py`（最後拼進 Studio 頁與彈出層樣式表）。依 [ADR 0119](adr/0119-themes-are-tokens-plus-traits-not-key-branches.md)，不要寫「主題名稱等於某某」的分支。
- **字幕外觀（手動）**：樣式配方 `caption_style/style_recipe.py`（`StyleRecipe`）、內建與自訂預設 `style_presets.py`、預設管理 `studio_style_panel.py`；2026-10-31源碼候選已退役獨立`style_library.py`，完整預設與單欄位分別由`scoped_preset.py`、`scoped_style.py`處理。每條字幕最終外觀 `style_resolution.resolve_cue_visual`；工作台面板 `caption_style/studio_style_controller.py`、`studio_style_widgets.py`；原譯排列 `bilingual_layout.py`、`bilingual_geometry.py`；字型 `font_system.py`、`font_metadata.py`、高級導出實際字型 `rendering/export_font_assets.py`；效果 DSL `effect_dsl.py`；動效庫 `motion_library.py`。
- **AI 字幕主題**：`caption_design/web_theme.py`（`WebThemeDocument`、`import_theme_archive`）、產生流程 `authored_generation.py`、AI 建議 `studio_ai.py`；工作台面板 `studio/studio_ai_flow.py`。
- **輸出渲染**：ASS 編譯 `rendering/ass_compiler.py`（`compile_ass`）、Remotion 渲染 `rendering/advanced_renderer.py`（`AdvancedRendererBackend`）與常駐服務 `rendering/renderer_service.py`、LIVE 預覽 `rendering/advanced_live_renderer.py` 與 `rendering/visual_runtime.py`；Node 端在倉庫根目錄 `renderer/`。壓制成片的 ffmpeg 指令在 `exports/studio_render.py` 的 `build_render_command`。

**不能漏**：預覽（LIVE）與成片（Remotion／ffmpeg）是兩套渲染，視覺改動要兩邊都測，並在真實視窗看像素（見 [檢查方法](VERIFICATION.md)）。

## 匯出

- 字幕檔：「導出字幕」→ `studio/studio_ass_flow.py` 的 `export_subtitles` → `exports/studio_export_ui.SubtitleExportDialog`（對話框自己寫入並顯示結果頁；格式卡片、分段選擇、短路徑、檔案預覽在 `exports/subtitle_export_widgets.py`，預覽檔名來自 `studio_subtitle_export.planned_subtitle_files`）→ `exports/studio_subtitle_export.export_subtitle_artifacts` / `export_language_layers`。
- 說話人管理：`studio/studio_speaker_manager.py` 的 `SpeakerManagerDialog`（一人一張卡，卡片在 `studio/studio_speaker_cards.py`）；用途「主要 / 遊戲聲 / 忽略」→ `recognition/speaker_recovery.apply_candidate_role`；批量整理 → `projects/speaker_organization.organization_command`。
- 壓制成片：`exports/studio_export_ui.py` 的匯出工作區（設定頁的卡片、摺疊、預設標籤、檔名框與樣式表在 `exports/export_setup_widgets.py`，分支 `claude/export-page-redesign-20261023`）→ `exports/studio_render.run_render_job`（佇列 `studio_render_queue.py`）；輸出前驗證 `exports/export_validation.py`。
- 單幀 `exports/frame_export.py`；音訊混音 `exports/audio_export.py`、`playback/audio_graph.py`。

## 播放器與音訊

`playback/studio_mpv.py`（mpv 子程序與 IPC）、`playback/playback_clock.py`（唯一的播放時鐘）、`playback/audio_engine.py`（音訊引擎，另開程序）。播放器與時鐘由 `studio/studio_video_canvas.MpvCanvas` 持有；關閉流程在 `studio/studio_ui.begin_close_page`。

## 介面翻譯

根目錄 `i18n.py`（`tr`、`translate`、`apply_ui_language`、`save_language`）與 `i18n_widgets.py`；翻譯檔在 `locales/`，規則見 [locales/README.md](../twobyteasr/locales/README.md)。新增介面字串後執行 `python scripts/i18n_locales.py missing` 找缺的翻譯；繁體中文由 `scripts/make_zh_hant.py` 產生，不要手改。辨識語言、字幕輸出語言是另一套設定（`subtitle_rules/language_rules.py`、設定 `subtitle_language`），和介面語言無關。

## 設定、資料位置、快取清理

一般設定 `storage/settings.py`；設定對話框 `app/application_settings.py` + `application_settings_ui.py`（儲存空間分頁 `storage/storage_ui.py`）；資料根目錄 `runtime_paths.py`；快取清點與刪除 `storage/storage_service.py`。

## 執行環境與子程序

啟動子程序一律用 `system/processes.py`（`popen_hidden_subprocess`、`run_hidden_subprocess`、`stop_process_tree`）；環境檢查 `system/environment.py`（`fast_preflight`、`ensure_environment_ready`）；修復 `twobyteasr/environment_repair.py`；GPU／CUDA 偵測 `system/hardware.py`。

## Windows／macOS 打包

- **Windows**：`scripts/build_desktop_exe.ps1 -Clean`（產生 `dist\2ByteASR`）→ PyInstaller 設定 `packaging/2byteasr_main.spec`（入口 `quick_start.py`、隨包資料、worker 複製、`twobyteasr` 鬆散原始碼）→ 安裝程式 `installer/2ByteASR-frozen.iss`。正式發布用 `scripts/release_pipeline.py`（`freeze` / `feed` / `upload` / `gitcode` 等子命令），更新元件分類在 `app/update_manifest.py`。程式內更新：檢查、驗證、下載與套用的邏輯在 `app/updater.py`，「發現新版本」對話框與檢查／下載的背景執行緒在 `app/update_dialog.py`，由 `MainWindow` 串起來。
- **macOS**：`packaging/macos/2byteasr_macos.spec`（入口 `scripts/macos_launch.py`），在 GitHub Actions `.github/workflows/macos-experimental.yml` 建置；說明見 [macOS 部署](deployment/macos-experimental.zh-CN.md)。
- 建置身分與來源指紋：`diagnostics/build_identity.py`。

**不能漏**：打包設定在建置時會 import `storage/settings.py` 與 `diagnostics/build_identity.py`；`twobyteasr` 的鬆散原始碼是給外部 Python 環境用的，2026-10-15 起按資料夾結構遞迴複製。驗收要用獨立輸出目錄，不要覆蓋日常使用的 `dist\2ByteASR`（見 [開發與測試](DEVELOPMENT.md)）。

---

## 還沒拆開的地方

這輪只搬位置與補說明，下面這些已知問題沒有修，留作後續：

- **大檔案**：`app/ui.py`（2026-10-15 把主視窗以外的類別拆到各自模組後約 1.05 萬行，其中 `MainWindow` 約 9 千行、近 300 個方法，本身還沒拆。檔內刻意留下首次設定流程函式與辨識後端的選項、檢查與儲存函式（`populate_available_asr_choices`、`startup_model_preflight`、`persist_asr_configuration`、`persist_ai_configuration` 等）：它們和 `MainWindow` 共用 `installed_model_keys`、`read_api_key` 等測試替換點，要搬就得連 `MainWindow` 的呼叫一起改，見 [拆分計畫](exec-plans/completed/2026-10-15-ui-py-split.md)）；`local_models/model_workshop.py`（約 6800 行，資料目錄與畫面混在一起）；`glossary/glossary_proofread.py`（約 5200 行，畫面與規則混在一起）；`studio/studio_timeline.py`（`WaveformTimeline` 一個類別約 4600 行）。
- **歷史循環**：根目錄 `subtitle_core.py` 與 `recognition/asr.py`、`recognition/cache.py`、`subtitle_rules/` 的 `correction`、`segmentation`、`timing`、`output`、`text_rules` 互相 `import *`；`segmentation` 與 `grouping`、`cue_cleanup`、`segmentation_alignment` 在檔尾互相 import。這幾個模組單獨先 import 會失敗，正式載入順序下正常。
- **重複實作**：
  - 詞庫替換三代並存（`subtitle_core.apply_active_canonical_replacements`、`glossary/domain_terms` 的對照替換、`terminology.TermResolver`）；前兩代在有詞庫快照時自動停用。
  - 學到的詞對照、詞條解析在 `glossary_learning` / `glossary_input` 與 `glossary_proofread` 各有一份。
  - 時間換算公式散在 `projected_cues`、`studio_caption_timeline`、`MediaTimeMapping` 與 `studio_media_pool` 等處；吸附有五處（`WaveformTimeline._snap_time`、`_snap_video_interval`、`studio_group_snap`、`timeline_razor.resolve`、未使用的 `studio_timing.snap_candidates`）。
  - 主影片序列與 V1 軌道在三處同步；最近工程有兩個寫入者（保留 18 筆與 10 筆）。
  - SRT 編譯（`subtitle_rules/output.render_srt` 與 `exports/studio_subtitle_export.compile_srt`）、ASS 編譯（`compile_ass` 與 `compile_ass_revision`）、字幕匯出畫面各有兩套。
  - `provider_for_stage` 定義在 5 處（`providers/endpoint_editor_ui.py`（原在 `app/ui.py`，`ui` 仍匯出同名）、`studio/studio_ui.py`、`caption_design/studio_ai.py`、`studio/studio_ai_flow.py`、`providers/ai_providers.py`）。
  - 供應商錯誤分類分散在 9 處。
- **畫面元件改資料**：`WaveformTimeline.set_project` 會呼叫 `ensure_independent_captions` 改寫工程，沒有經過撤銷堆疊。
- **純資料模組 import Qt**：`projects/studio_project.py` 只為檢查顏色字串 import `QColor`；`timeline/` 的指令模組依賴 `QUndoCommand`。
- **跨資料夾的共用小工具**：`studio/studio_helpers.py`、`studio/studio_widgets.py` 被 `projects/`、`media/`、`rendering/`、`caption_style/` 使用。

## 舊位置 → 新位置（常用模組）

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/ui.py` | `twobyteasr/app/ui.py` |
| `twobyteasr/service.py` | `twobyteasr/recognition/service.py` |
| `twobyteasr/runtime.py` | `twobyteasr/recognition/run_context.py`（改名） |
| `twobyteasr/models.py` | `twobyteasr/recognition/transcript_data.py`（改名） |
| `twobyteasr/recognition_plan.py` | `twobyteasr/recognition/text_ai_plan.py`（改名） |
| `twobyteasr/project_profiles.py` | `twobyteasr/recognition/recognition_profiles.py`（改名） |
| `twobyteasr/theme_persistence.py` | `twobyteasr/storage/atomic_files.py`（改名） |
| `twobyteasr/asr.py`、`cache.py`、`reporting.py` | `twobyteasr/recognition/` |
| `twobyteasr/segmentation.py`、`grouping.py`、`polishing.py`、`text_rules.py`、`timing.py`、`output.py` | `twobyteasr/subtitle_rules/` |
| `twobyteasr/settings.py` | `twobyteasr/storage/settings.py` |
| `twobyteasr/studio_ui.py`、`studio_timeline.py`、`studio_workspace.py` | `twobyteasr/studio/` |
| `twobyteasr/studio_project.py`、`studio_project_controller.py`、`studio_session.py` | `twobyteasr/projects/` |
| `twobyteasr/studio_commands.py`、`studio_edit_sequence.py`、`media_time.py`、`clip_time_mapper.py` | `twobyteasr/timeline/` |
| `twobyteasr/studio_mpv.py`、`playback_clock.py`、`audio_engine.py` | `twobyteasr/playback/` |
| `twobyteasr/ui_theme.py`、`theme_manager.py`、`studio_theme.py` | `twobyteasr/design/` |
| `twobyteasr/llm_config.py`、`ai_providers.py`、`provider_service.py` | `twobyteasr/providers/` |
| `twobyteasr/model_workshop.py`、`model_registry.py` | `twobyteasr/local_models/` |
| `twobyteasr/processes.py`、`environment.py`、`hardware.py`、`runtime_registry.py` | `twobyteasr/system/` |
| `twobyteasr/build_identity.py`、`startup_trace.py` | `twobyteasr/diagnostics/` |
| `twobyteasr/*_audit.py` 等驗收腳本 | `twobyteasr/acceptance/` |

全部 680 筆見 [模組搬移對照表](MODULE_MOVES.md)（由 `scripts/module_moves.json` 產生）。


## 2026-11-13 首次选择与术语卡片接续

完整当前来源见本轮交付。首次资格在app/onboarding.py，选择关闭门在app/quick_setup.py，方案/教学衔接在app/ui.py，教学required行为在app/home_tour.py；术语文字/分类几何在glossary/glossary_term_cards.py，工具栏及时重排在glossary/main_ui_glossary.py。正常窗口验收为acceptance/vm2_onboarding_audit.py。[来源与检查](../releases/daily-vm2-onboarding-20261113/README.zh-CN.md)。
