# 十五個重點模組的風險檔案

由 `history/module_report.py` 從 `data/` 產生。數字的意義：

- **改動提交**：main 上真的改到函式內容的提交；註解、空白與換行不算。多數提交是整版快照，次數代表「出現在幾次發行或修正裡」。
- **修復**：發行說明中列出的使用者可見修復，共 216 項，一項可同時屬於多個模組。
- **測試缺口**：現行版本在 Linux 跑完全部測試檔時，三個敘述以上、卻沒有任何測試執行到的函式。只在 Windows 執行的程式碼也會算在內。
- **高風險函式**：依改過的版本數、函式大小與呼叫者數排名；這個排名的準確度見 [REPORT.md](REPORT.md)。

## 總表

| 模組 | 檔案 | 改動提交 | 函式修改 | 歷史修復 | 有修復的版本 | 沒有測試執行到 | 只有一個測試檔執行到 | 仍開著的已證實缺陷 |
|---|--:|--:|--:|--:|--:|--:|--:|---|
| [時間軸](#時間軸) | 132 | 37 | 1110 | 35 | 24 | 188/2301（8%） | 480 | R6、R7、R8、R9、D2、D6、D10、D11 |
| [字幕讀寫](#字幕讀寫) | 18 | 41 | 245 | 10 | 8 | 22/268（8%） | 58 | D1、D9 |
| [播放器](#播放器) | 125 | 44 | 1432 | 29 | 21 | 353/2167（16%） | 369 | — |
| [AI校對](#ai校對) | 154 | 44 | 2005 | 27 | 19 | 419/2886（14%） | 603 | D4、D5、P1 |
| [斷句](#斷句) | 43 | 38 | 716 | 18 | 15 | 41/531（7%） | 54 | D1、D5、D9、P2 |
| [翻譯](#翻譯) | 33 | 36 | 446 | 10 | 8 | 121/621（19%） | 157 | R6、R10、R14、D4、D8、S2 |
| [工程格式](#工程格式) | 70 | 46 | 816 | 25 | 17 | 137/940（14%） | 104 | R5、R7、R13 |
| [歷史](#歷史) | 22 | 34 | 494 | 8 | 8 | 61/514（11%） | 106 | R7、R10、R12、D2、D3、P1 |
| [快取](#快取) | 37 | 29 | 218 | 9 | 9 | 21/392（5%） | 62 | — |
| [匯出](#匯出) | 119 | 36 | 1004 | 30 | 16 | 257/1349（19%） | 266 | R4、P1 |
| [說話人](#說話人) | 27 | 22 | 275 | 7 | 6 | 79/345（22%） | 54 | — |
| [音訊](#音訊) | 69 | 30 | 293 | 5 | 5 | 149/851（17%） | 306 | R9、D6、D10 |
| [背景任務](#背景任務) | 289 | 55 | 3084 | 49 | 28 | 536/3915（13%） | 786 | R3、P1、S1 |
| [UI事件](#ui事件) | 731 | 67 | 7331 | 67 | 29 | 2732/15406（17%） | 3482 | R4、R11、R12 |
| [封裝](#封裝) | 38 | 35 | 261 | 14 | 13 | 73/451（16%） | 141 | R3 |

## 時間軸

**高風險檔案**：`studio/studio_timeline.py`（35）、`timeline/studio_media_pool.py`（15）、`timeline/studio_clip_edit.py`（15）、`studio/studio_video_track.py`（12）、`timeline/studio_track_delete.py`（11）、`timeline/studio_caption_timeline.py`（10）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `timeline/studio_clip_edit.py::_finalize_edit` | 7 | 48 | 14 | 72 |
| `timeline/studio_clip_edit.py::_working_copy` | 5 | 42 | 17 | 72 |
| `timeline/source_selection.py::SourceInsertCommand.__init__` | 3 | 73 | 8 | 52 |
| `timeline/studio_edit_sequence.py::projected_cues` | 3 | 42 | 48 | 683 |
| `studio/studio_timeline.py::WaveformTimeline.refresh_media_graph` | 6 | 33 | 21 | 125 |
| `timeline/studio_transitions.py::transition_windows` | 2 | 44 | 15 | 384 |
| `timeline/studio_caption_timeline.py::caption_replacement_receipts` | 4 | 76 | 3 | 48 |
| `studio/timeline_media_lanes.py::TimelineMediaLanesMixin._update_clip_drag` | 3 | 86 | 3 | 9 |

**主要共同變更模組**（同一項修復同時涉及）：背景任務（6）、播放器（6）、UI事件（5）、AI校對（4）、斷句（4）、匯出（4）

**歷史修復次數**：35 項，分布在 24 個版本

**回歸類型**：語言與模型路由（5）、審核與列表跳行、視口（5）、文字保真／最後一步整份失敗（5）、軌道與片段歸屬（5）、時間或位置偏移（3）、譯文遺失或錯位（3）、隱藏內容仍輸出或可命中（3）、播放器準備・暫停・跳轉狀態（3）

**測試缺口**：188 個函式沒有任何測試執行到，480 個只有一個測試檔執行到。最大的幾個：`timeline/cut_cli.py::cmd_render`（65 敘述）、`studio/studio_video_track.py::paint_candidate_lane`（65 敘述）、`studio/timeline_feedback.py::TimelineFeedbackMixin._paint_media_razor`（47 敘述）、`timeline/lottie_import.py::_Importer._animator`（44 敘述）、`studio/timeline_razor.py::_paint_cut`（41 敘述）

**沒有通過的測試檔**：49 個在 Windows 沒有通過，其中 39 個在 Linux 也沒有通過；多數是測試過期，不等於 49 個缺陷。最近才開始失敗的：`test_studio_editing_20261217.py`（1.3.3）、`test_universal_clip_preview.py`（1.3.2）、`test_long_still_media.py`（1.3.2）、`test_manual_translation_daily_integration.py`（1.3.2）、`test_picture_padding.py`（1.3.1）、`test_keyframe_motion_tools.py`（1.3.0）、`test_studio_interaction_style.py`（1.2.2）、`test_caption_hidden_bulk_panel.py`（1.1.5）

**仍然保留的歷史問題**

- R6（曾正常後來壞掉，0.9.4 起）波紋刪除後，剩下的字幕得到另一句的譯文
- R7（曾正常後來壞掉，1.3.0 起）刪掉某軌最後一段有聲音的片段時拋出 IndexError，修改已套用但不在歷史裡
- R8（曾正常後來壞掉，1.2.2 起）更換來源檔會改動已鎖定的軌
- R9（曾正常後來壞掉，1.3.2 起）沒有聲音的軌，最後一段畫面消失時音量關鍵幀一起不見
- D2（功能第一次出現就有，1.2.2 起）切割點上另有重疊的獨立聲音時，復原會失敗
- D6（功能第一次出現就有，0.5.0 起）非 1 倍速片段每拉一次邊緣就偏一點，切割後累積漂移 1～3 毫秒
- D10（功能第一次出現就有，1.2.2 起）拆出聲音會改動已鎖定的聲音軌
- D11（功能第一次出現就有，1.3.2 起）貼上、換軌與空軌的邊界：換成較短的檔案後貼上會超出檔尾、鎖定軌旁不能複製、空聲音軌不能解鎖、貼回的聲音軌留下空軌

## 字幕讀寫

**高風險檔案**：`subtitle_core.py`（32）、`rendering/ass_compiler.py`（16）、`studio/studio_ass_flow.py`（12）、`subtitle_rules/output.py`（11）、`rendering/ass_compile_actor.py`（3）、`projects/subtitle_import.py`（3）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `projects/subtitle_import.py::read_subtitles` | 2 | 80 | 4 | 11 |
| `subtitle_core.py::add_learned_mapping` | 5 | 56 | 3 | 36 |
| `rendering/ass_compiler.py::compile_ass` | 8 | 23 | 7 | 84 |

**主要共同變更模組**（同一項修復同時涉及）：匯出（4）、播放器（3）、UI事件（2）、翻譯（1）

**歷史修復次數**：10 項，分布在 8 個版本

**回歸類型**：樣式傳遞（3）、譯文遺失或錯位（2）、時間或位置偏移（2）、匯出內容正確性（1）、審核與列表跳行、視口（1）、軌道與片段歸屬（1）、操作沒有反應或沒有說明（1）

**測試缺口**：22 個函式沒有任何測試執行到，58 個只有一個測試檔執行到。最大的幾個：`studio/studio_ass_flow.py::StudioAssFlowMixin.render_truth_probe`（78 敘述）、`studio/subtitle_diff_ui.py::open_subtitle_diff`（35 敘述）、`studio/supplement_import_ui.py::confirm_import`（26 敘述）、`studio/subtitle_sync_ui.py::open_subtitle_sync`（24 敘述）、`studio/subtitle_sync_ui.py::speech_source_for`（21 敘述）

**沒有通過的測試檔**：8 個在 Windows 沒有通過，其中 7 個在 Linux 也沒有通過；多數是測試過期，不等於 8 個缺陷。最近才開始失敗的：`test_studio_lyrics_alignment.py`（1.2.2）、`test_caption_language_transforms.py`（0.9.0）、`test_round34_api_chain_fixes.py`（0.6.5）

**仍然保留的歷史問題**

- D1（功能第一次出現就有，0.5.0 起）口語數字數值錯誤：三千五→3005、二百五→205、一万二→10002；三点一刻→3.1刻
- D9（功能第一次出現就有，0.6.5 起）合併交換過先後的字幕，或相鄰兩字先後改過後，逐字時間遺失

## 播放器

**高風險檔案**：`studio/studio_playback_flow.py`（27）、`studio/studio_video_canvas.py`（25）、`playback/studio_mpv.py`（24）、`rendering/caption_scene.py`（22）、`rendering/advanced_renderer.py`（21）、`studio/studio_loading.py`（17）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `rendering/caption_scene.py::CaptionScene.work` | 11 | 92 | 27 | 187 |
| `rendering/advanced_live_renderer.py::render_live_snapshot` | 9 | 147 | 14 | 221 |
| `studio/studio_video_canvas.py::MpvCanvas.__init__` | 15 | 141 | 6 | 355 |
| `rendering/caption_scene.py::CaptionScene.scene_items` | 8 | 53 | 6 | 179 |
| `studio/studio_playback_flow.py::StudioPlaybackFlowMixin._toggle_playback` | 6 | 48 | 7 | 3 |
| `rendering/advanced_renderer.py::compile_composition_data` | 12 | 85 | 4 | 15 |
| `studio/studio_playback_flow.py::StudioPlaybackFlowMixin._position_changed` | 8 | 64 | 4 | 184 |
| `playback/studio_mpv.py::MpvController.__init__` | 4 | 36 | 12 | 24 |

**主要共同變更模組**（同一項修復同時涉及）：時間軸（6）、匯出（5）、字幕讀寫（3）、UI事件（3）、音訊（2）、工程格式（2）

**歷史修復次數**：29 項，分布在 21 個版本

**回歸類型**：播放器準備・暫停・跳轉狀態（15）、匯出內容正確性（5）、時間或位置偏移（3）、審核與列表跳行、視口（2）、隱藏內容仍輸出或可命中（2）、樣式傳遞（1）、視窗幾何與重繪（1）、軌道與片段歸屬（1）

**測試缺口**：353 個函式沒有任何測試執行到，369 個只有一個測試檔執行到。最大的幾個：`playback/rolling_transport.py::_render`（184 敘述）、`playback/space_composer.py::Frame._draw`（109 敘述）、`rendering/caption_proxy.py::CaptionProxyStore._run`（68 敘述）、`studio/legacy_source_monitor.py::SourceMonitor.__init__`（59 敘述）、`rendering/caption_motion_process.py::CaptionMotionSession._run`（53 敘述）

**沒有通過的測試檔**：46 個在 Windows 沒有通過，其中 40 個在 Linux 也沒有通過；多數是測試過期，不等於 46 個缺陷。最近才開始失敗的：`test_owned_audio_tail.py`（1.3.2）、`test_picture_padding.py`（1.3.1）、`test_studio_polish_feedback.py`（1.3.0）、`test_object_mask_selection_20261204.py`（1.3.0）、`test_export_decode_work.py`（1.3.0）、`test_mask_frame_editing.py`（1.3.0）、`test_decode_selection_observation.py`（1.2.2）、`test_studio_qt_preview.py`（1.2.2）

**已修復的問題**：R2 Mac 開啟工程時停在「準備播放器」（0.9.0 壞掉，1.3.3 修好）

**仍然保留的歷史問題**

- 本次沒有證實到仍開著的問題；不代表沒有。

## AI校對

**高風險檔案**：`subtitle_rules/polishing.py`（27）、`studio/studio_find_replace.py`（22）、`studio/studio_review_ui.py`（22）、`glossary/glossary_proofread.py`（22）、`glossary/main_ui_glossary.py`（19）、`subtitle_rules/studio_qc.py`（15）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `glossary/glossary_proofread.py::GlossaryProofreadPage._apply_filter` | 10 | 128 | 22 | 20 |
| `subtitle_rules/current_issues.py::current_issue_view` | 6 | 247 | 16 | 240 |
| `glossary/glossary_proofread.py::GlossaryProofreadPage._run` | 12 | 163 | 12 | 13 |
| `studio/studio_review_ui.py::StudioReviewMixin._refresh_review_summary_strip` | 10 | 197 | 10 | 10 |
| `glossary/terminology.py::snapshot_glossaries` | 6 | 78 | 26 | 66 |
| `glossary/glossary_proofread.py::GlossaryProofreadPage._write` | 9 | 95 | 9 | 15 |
| `studio/studio_review_ui.py::StudioReviewMixin._set_review_mode` | 7 | 83 | 11 | 9 |
| `glossary/terminology.py::TermResolver.__init__` | 5 | 65 | 14 | 97 |

**主要共同變更模組**（同一項修復同時涉及）：斷句（4）、時間軸（4）、UI事件（4）、背景任務（2）、播放器（1）、歷史（1）

**歷史修復次數**：27 項，分布在 19 個版本

**回歸類型**：審核與列表跳行、視口（7）、詞庫與學習規則（6）、文字保真／最後一步整份失敗（4）、數字與單位改寫（2）、遲到結果或錯誤歸屬（2）、快捷鍵語意（2）、操作沒有反應或沒有說明（2）、版面與縮放裁切（1）

**測試缺口**：419 個函式沒有任何測試執行到，603 個只有一個測試檔執行到。最大的幾個：`studio/studio_review_ui.py::StudioReviewMixin._show_current_issue_details`（108 敘述）、`glossary/official_dictionary_ui.py::OfficialDictionaryDialog.__init__`（87 敘述）、`glossary/zstd_decode.py::_sequences`（78 敘述）、`studio/studio_find_replace.py::GlossaryReviewDialog._choose_recognition_entities`（75 敘述）、`studio/studio_review_ui.py::StudioReviewMixin._start_firered_candidate`（68 敘述）

**沒有通過的測試檔**：68 個在 Windows 沒有通過，其中 66 個在 Linux 也沒有通過；多數是測試過期，不等於 68 個缺陷。最近才開始失敗的：`test_glossary_proofread.py`（1.3.3）、`test_round19_live_web_preview.py`（1.3.2）、`test_smart_glossary.py`（1.3.2）、`test_studio_qt_preview.py`（1.2.2）、`test_style_visual_presets.py`（1.2.2）、`test_batch_replace_dialog.py`（1.2.2）、`test_preview_log_cache_lifecycle.py`（1.2.2）、`test_current_issue_editor.py`（1.1.4）

**仍然保留的歷史問題**

- D4（功能第一次出現就有，0.8.7 起）背景翻譯或聽校晚到時，寫進已經鎖定的說話人字幕
- D5（功能第一次出現就有，1.1.5 起）手動改過的字幕經拆分、合併、複製或波紋切斷後，失去「手動文字」保護
- P1（只修好部分情形，1.1.5 起）檔案被防毒或同步軟體短暫占用時，只有工程檔會等待，其他存檔立刻失敗

## 斷句

**高風險檔案**：`subtitle_rules/grouping.py`（25）、`subtitle_rules/sentence_refine.py`（20）、`subtitle_rules/segmentation.py`（19）、`subtitle_rules/grouping_request.py`（14）、`subtitle_rules/text_rules.py`（13）、`studio/studio_sentence_refine_ui.py`（11）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `subtitle_rules/grouping_quality.py::quality_for_segments` | 7 | 123 | 6 | 30 |
| `studio/studio_sentence_refine_ui.py::StudioSentenceRefineMixin.run_sentence_refine` | 9 | 59 | 7 | 1 |
| `subtitle_rules/grouping_quality.py::BoundaryQuality.__init__` | 6 | 219 | 4 | 41 |
| `subtitle_rules/english_segmentation.py::break_scores` | 3 | 54 | 11 | 18 |
| `subtitle_rules/grouping_quality.py::cues_from_quality` | 4 | 119 | 4 | 21 |
| `subtitle_rules/grouping.py::call_grouping_api` | 18 | 504 | 3 | 18 |
| `subtitle_rules/grouping_contract.py::validate_grouping_result` | 2 | 55 | 10 | 51 |
| `subtitle_rules/display_timing.py::protect_runtime_display_tails` | 5 | 56 | 4 | 18 |

**主要共同變更模組**（同一項修復同時涉及）：AI校對（4）、時間軸（4）、背景任務（3）、UI事件（2）、快取（1）

**歷史修復次數**：18 項，分布在 15 個版本

**回歸類型**：文字保真／最後一步整份失敗（12）、數字與單位改寫（4）、語言與模型路由（2）、狀態誤報（1）、遲到結果或錯誤歸屬（1）、雲端續傳・重試・計費（1）、操作沒有反應或沒有說明（1）

**測試缺口**：41 個函式沒有任何測試執行到，54 個只有一個測試檔執行到。最大的幾個：`subtitle_rules/segmentation.py::repair_category_field_list_cues`（58 敘述）、`recognition/grouping_checkpoint.py::resume`（58 敘述）、`studio/studio_sentence_refine_ui.py::SentenceRefineWorker.run`（53 敘述）、`subtitle_rules/grouping_quality_request.py::split_request_source`（46 敘述）、`subtitle_rules/text_rules.py::balanced_partition_word_run`（39 敘述）

**沒有通過的測試檔**：30 個在 Windows 沒有通過，其中 30 個在 Linux 也沒有通過；多數是測試過期，不等於 30 個缺陷。最近才開始失敗的：`test_terminology_polish_budget.py`（1.2.2）、`test_manual_language_first.py`（1.2.2）、`test_ai_failure_escalation.py`（1.2.2）、`test_ai_stage_hardening.py`（1.2.0）、`test_source_local_grouping_recovery.py`（1.1.5）、`test_feedback_english_quality.py`（1.1.0）、`test_japanese_two_line_cues.py`（0.9.8）、`test_european_subtitles.py`（0.9.8）

**仍然保留的歷史問題**

- D1（功能第一次出現就有，0.5.0 起）口語數字數值錯誤：三千五→3005、二百五→205、一万二→10002；三点一刻→3.1刻
- D5（功能第一次出現就有，1.1.5 起）手動改過的字幕經拆分、合併、複製或波紋切斷後，失去「手動文字」保護
- D9（功能第一次出現就有，0.6.5 起）合併交換過先後的字幕，或相鄰兩字先後改過後，逐字時間遺失
- P2（只修好部分情形，0.9.51 起）字幕交界處的空白可能留在前一句尾端

## 翻譯

**高風險檔案**：`subtitle_rules/subtitle_translation.py`（25）、`studio/studio_translation_dialog.py`（17）、`caption_style/bilingual_layout.py`（16）、`subtitle_rules/recognition_translation.py`（14）、`studio/studio_bilingual.py`（13）、`studio/studio_translation_edit.py`（9）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `subtitle_rules/subtitle_translation.py::translate` | 19 | 333 | 6 | 26 |
| `studio/studio_translation_dialog.py::SubtitleTranslationDialog._on_finished` | 10 | 131 | 4 | 5 |
| `timeline/caption_translation_splice.py::TranslationSplice.__init__` | 4 | 69 | 6 | 69 |
| `subtitle_rules/subtitle_translation.py::apply_translation_result` | 6 | 59 | 4 | 24 |
| `subtitle_rules/subtitle_translation.py::statuses` | 4 | 44 | 5 | 24 |
| `subtitle_rules/subtitle_translation.py::validate_translation` | 8 | 82 | 3 | 27 |
| `glossary/translation_terms.py::normalize` | 4 | 30 | 17 | 155 |
| `subtitle_rules/subtitle_translation.py::_migrated_container` | 3 | 32 | 16 | 133 |

**主要共同變更模組**（同一項修復同時涉及）：匯出（3）、時間軸（3）、說話人（2）、字幕讀寫（1）、歷史（1）、工程格式（1）

**歷史修復次數**：10 項，分布在 8 個版本

**回歸類型**：譯文遺失或錯位（7）、隱藏內容仍輸出或可命中（2）、匯出內容正確性（1）、遲到結果或錯誤歸屬（1）、文字保真／最後一步整份失敗（1）、數字與單位改寫（1）

**測試缺口**：121 個函式沒有任何測試執行到，157 個只有一個測試檔執行到。最大的幾個：`studio/translation_engine_dialog.py::TranslationEngineDialog.__init__`（77 敘述）、`studio/translation_sentence_refine.py::start`（75 敘述）、`glossary/multilingual_terms_ui.py::import_dialog`（69 敘述）、`glossary/multilingual_terms_ui.py::run_name_search`（50 敘述）、`studio/translation_actions.py::open_translation_settings`（42 敘述）

**沒有通過的測試檔**：9 個在 Windows 沒有通過，其中 9 個在 Linux 也沒有通過；多數是測試過期，不等於 9 個缺陷。最近才開始失敗的：`test_cleanup_translation_atomic.py`（1.2.2）、`test_bilingual_cuelist.py`（1.2.2）、`test_editor_cycle_defaults.py`（1.1.0）、`test_translation_name_contract.py`（1.0.2）、`test_open_followup_controls.py`（0.9.51）

**仍然保留的歷史問題**

- R6（曾正常後來壞掉，0.9.4 起）波紋刪除後，剩下的字幕得到另一句的譯文
- R10（曾正常後來壞掉，1.2.3 起）64 句以上的工程拆分有譯文的字幕後，歷史不能再往回走
- R14（曾正常後來壞掉，1.0.2 起）同一個詞有兩種譯名時，譯文兩種都沒用也不會提醒
- D4（功能第一次出現就有，0.8.7 起）背景翻譯或聽校晚到時，寫進已經鎖定的說話人字幕
- D8（功能第一次出現就有，0.8.7 起）清空過的譯文，拆分後後半句又會被機器翻譯填回；合併拆過的片段會重複譯文
- S2（結構問題，0.8.7 起）譯文版本號的兩個函式各有兩份

## 工程格式

**高風險檔案**：`studio/studio_workspace.py`（36）、`projects/studio_project_controller.py`（31）、`projects/studio_project.py`（28）、`storage/settings.py`（26）、`studio/studio_project_flow.py`（20）、`projects/studio_runtime_state.py`（17）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `projects/studio_project.py::load_project` | 9 | 68 | 36 | 387 |
| `projects/project_dirty_guard.py::ProjectDirtyGuard.confirm` | 5 | 57 | 16 | 38 |
| `projects/studio_project.py::project_from_runtime_cues` | 8 | 62 | 6 | 42 |
| `storage/settings.py::_merge_known_settings` | 15 | 174 | 4 | 57 |
| `projects/project_display_name.py::display_project_name` | 3 | 52 | 11 | 209 |
| `studio/studio_workspace.py::StudioWorkspaceBuilder.build_steps` | 23 | 1653 | 3 | 323 |
| `projects/studio_project_controller.py::StudioProjectController._open_project_steps` | 26 | 500 | 3 | 191 |
| `projects/studio_runtime_state.py::ProjectStateRuntime.reindex_cues` | 4 | 37 | 11 | 600 |

**主要共同變更模組**（同一項修復同時涉及）：UI事件（5）、匯出（4）、背景任務（3）、播放器（2）、時間軸（2）、翻譯（1）

**歷史修復次數**：25 項，分布在 17 個版本

**回歸類型**：工程儲存／開啟失敗（11）、遲到結果或錯誤歸屬（6）、播放器準備・暫停・跳轉狀態（2）、詞庫與學習規則（1）、匯出內容正確性（1）、隱藏內容仍輸出或可命中（1）、對話框與下拉生命週期（1）、崩潰與執行緒所有權（1）

**測試缺口**：137 個函式沒有任何測試執行到，104 個只有一個測試檔執行到。最大的幾個：`storage/storage_relocation.py::plan_relocation`（97 敘述）、`storage/storage_relocation.py::_move_part`（91 敘述）、`projects/studio_save.py::persist_with_progress`（68 敘述）、`storage/storage_relocation_ui.py::RelocationDialog.__init__`（61 敘述）、`storage/storage_relocation.py::_rewrite_runtime_tree`（44 敘述）

**沒有通過的測試檔**：123 個在 Windows 沒有通過，其中 115 個在 Linux 也沒有通過；多數是測試過期，不等於 123 個缺陷。最近才開始失敗的：`test_glossary_proofread.py`（1.3.3）、`test_application_presentation.py`（1.3.3）、`test_universal_clip_preview.py`（1.3.2）、`test_studio_project.py`（1.3.1）、`test_candy_prompts.py`（1.3.1）、`test_w2e_object_mask_and_tracking.py`（1.3.0）、`test_caption_preview_window.py`（1.2.2）、`test_cleanup_translation_atomic.py`（1.2.2）

**已修復的問題**：R1 功能頁切換後存檔失敗（IndexError）（0.8.2 壞掉，0.8.5 修好）、D7 存檔時把主影片長度拉長到時間軸結尾（0.6.5 起就有，1.3.3 之後的 main（PR 68） 修好）

**仍然保留的歷史問題**

- R5（曾正常後來壞掉，1.3.2 起）1.3.2 起存的工程，1.3.1 以前的版本全部打不開
- R7（曾正常後來壞掉，1.3.0 起）刪掉某軌最後一段有聲音的片段時拋出 IndexError，修改已套用但不在歷史裡
- R13（曾正常後來壞掉，1.3.1 起）連續兩次當掉後選「不保存」，下次開啟又把更早的那份帶回來

## 歷史

**高風險檔案**：`timeline/studio_commands.py`（25）、`projects/studio_revisions.py`（21）、`recognition/recognition_history.py`（20）、`timeline/studio_edit_commands.py`（9）、`projects/timing_journal.py`（5）、`studio/caption_clipboard.py`（5）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `timeline/studio_commands.py::BatchReplaceTextCommand.__init__` | 10 | 121 | 9 | 48 |
| `timeline/studio_commands.py::SetCueFieldsCommand.__init__` | 8 | 67 | 16 | 62 |
| `timeline/studio_commands.py::_commit_mutation` | 8 | 52 | 42 | 254 |
| `timeline/studio_commands.py::SetCueFieldsCommand._apply` | 5 | 35 | 28 | 62 |
| `timeline/studio_commands.py::SpliceCuesCommand.__init__` | 6 | 32 | 12 | 44 |
| `recognition/recognition_history.py::RecognitionHistoryPage._show_detail` | 9 | 89 | 3 | 1 |
| `timeline/studio_commands.py::merge_cues_command` | 5 | 46 | 4 | 15 |
| `studio/history_drawer_ui.py::HistoryStack.push` | 2 | 32 | 255 | 208 |

**主要共同變更模組**（同一項修復同時涉及）：時間軸（3）、UI事件（2）、翻譯（1）、快取（1）、說話人（1）、AI校對（1）

**歷史修復次數**：8 項，分布在 8 個版本

**回歸類型**：遲到結果或錯誤歸屬（2）、工程儲存／開啟失敗（2）、軌道與片段歸屬（2）、譯文遺失或錯位（1）、樣式傳遞（1）

**測試缺口**：61 個函式沒有任何測試執行到，106 個只有一個測試檔執行到。最大的幾個：`app/link_history.py::DownloadHistoryPage.__init__`（41 敘述）、`studio/clipboard_history.py::paste`（34 敘述）、`recognition/recognition_history.py::RecognitionHistoryPage._emit_full`（28 敘述）、`recognition/recognition_history.py::RecognitionHistoryDetail._load_report_page`（24 敘述）、`projects/timing_journal_process.py::_JournalTrees.read`（22 敘述）

**沒有通過的測試檔**：16 個在 Windows 沒有通過，其中 16 個在 Linux 也沒有通過；多數是測試過期，不等於 16 個缺陷。最近才開始失敗的：`test_history_json_page_20261122.py`（1.3.3）、`test_perf_r3_zeroing.py`（1.3.2）、`test_caption_preview_window.py`（1.2.2）、`test_long_project_revision_cost.py`（1.2.2）、`test_cover_edit_performance.py`（1.2.2）、`test_page_open_history.py`（1.1.4）、`test_studio_qc.py`（1.0.2）、`test_speaker_manager.py`（0.9.6）

**仍然保留的歷史問題**

- R7（曾正常後來壞掉，1.3.0 起）刪掉某軌最後一段有聲音的片段時拋出 IndexError，修改已套用但不在歷史裡
- R10（曾正常後來壞掉，1.2.3 起）64 句以上的工程拆分有譯文的字幕後，歷史不能再往回走
- R12（曾正常後來壞掉，1.3.0 起）物件遮罩追蹤完成後，結果卡片一閃就沒
- D2（功能第一次出現就有，1.2.2 起）切割點上另有重疊的獨立聲音時，復原會失敗
- D3（功能第一次出現就有，1.2.2 起）復原過文字、時間、移動、換軌或手打譯文後，歷史紀錄打不開較早的狀態
- P1（只修好部分情形，1.1.5 起）檔案被防毒或同步軟體短暫占用時，只有工程檔會等待，其他存檔立刻失敗

## 快取

**高風險檔案**：`recognition/cache.py`（20）、`rendering/caption_playback_cache.py`（18）、`playback/waveform_cache.py`（7）、`rendering/caption_pixel_cache.py`（6）、`rendering/live_layer_cache.py`（4）、`projects/project_read_cache.py`（4）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `recognition/cache.py::cache_stage_signature` | 13 | 114 | 7 | 41 |
| `recognition/cache.py::run_cached_api_batch` | 6 | 78 | 6 | 13 |
| `rendering/live_layer_cache.py::LiveLayerCache.store` | 2 | 40 | 43 | 10 |
| `exports/render_cache_worker.py::run` | 1 | 147 | 5 | 6 |
| `recognition/cache.py::decode_audio_to_array` | 3 | 28 | 4 | 10 |

**主要共同變更模組**（同一項修復同時涉及）：背景任務（3）、匯出（2）、封裝（1）、UI事件（1）、歷史（1）、斷句（1）

**歷史修復次數**：9 項，分布在 9 個版本

**回歸類型**：崩潰與執行緒所有權（2）、安裝環境・路徑・平台（1）、效能與等待（1）、樣式傳遞（1）、文字保真／最後一步整份失敗（1）、匯出內容正確性（1）、播放器準備・暫停・跳轉狀態（1）、雲端續傳・重試・計費（1）

**測試缺口**：21 個函式沒有任何測試執行到，62 個只有一個測試檔執行到。最大的幾個：`studio/studio_prerender.py::WorkArea._shift_window`（22 敘述）、`playback/render_cache_verify.py::verify`（22 敘述）、`studio/studio_prerender.py::WorkArea._verified`（20 敘述）、`studio/source_media_cache.py::SourceMediaResolver._work`（20 敘述）、`playback/rolling_prefetch.py::DecoderPair.retarget`（15 敘述）

**沒有通過的測試檔**：7 個在 Windows 沒有通過，其中 5 個在 Linux 也沒有通過；多數是測試過期，不等於 7 個缺陷。最近才開始失敗的：`test_caption_scene_shared_raster.py`（0.9.8）、`test_caption_worker_retirement.py`（0.9.4）、`test_stall_stage1_incremental.py`（0.9.2）

**仍然保留的歷史問題**

- 本次沒有證實到仍開著的問題；不代表沒有。

## 匯出

**高風險檔案**：`exports/studio_export_ui.py`（26）、`exports/studio_subtitle_export.py`（19）、`exports/studio_render.py`（17）、`exports/static_caption_export.py`（15）、`exports/export_timeline.py`（13）、`exports/export_filtergraph.py`（13）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `exports/studio_render.py::run_render_job` | 12 | 227 | 8 | 43 |
| `exports/studio_export_ui.py::StudioExportWorkspace._target_changed` | 7 | 60 | 15 | 29 |
| `exports/audio_export.py::compile_audio_mix` | 7 | 60 | 11 | 32 |
| `exports/studio_subtitle_export.py::export_language_layers` | 9 | 102 | 6 | 18 |
| `exports/studio_subtitle_export.py::export_subtitle_artifacts` | 9 | 72 | 7 | 41 |
| `studio/studio_finish_flow.py::refresh_finish_checklist` | 4 | 50 | 20 | 194 |
| `exports/frame_export.py::save_project_frame` | 6 | 131 | 5 | 10 |
| `exports/effect_frames.py::keyed_frames` | 3 | 285 | 5 | 50 |

**主要共同變更模組**（同一項修復同時涉及）：播放器（5）、字幕讀寫（4）、時間軸（4）、工程格式（4）、翻譯（3）、封裝（3）

**歷史修復次數**：30 項，分布在 16 個版本

**回歸類型**：匯出內容正確性（14）、譯文遺失或錯位（4）、安裝環境・路徑・平台（4）、隱藏內容仍輸出或可命中（3）、播放器準備・暫停・跳轉狀態（2）、時間或位置偏移（2）、效能與等待（1）、操作沒有反應或沒有說明（1）

**測試缺口**：257 個函式沒有任何測試執行到，266 個只有一個測試檔執行到。最大的幾個：`exports/gpu_caption_tiles.py::tiles`（80 敘述）、`exports/roughcut_windows.py::prepared_part`（76 敘述）、`exports/cuda_effect_route.py::pump_frames`（68 敘述）、`exports/subtitle_rescue_ui.py::SubtitleRescueDialog.__init__`（65 敘述）、`exports/parallel_video_export.py::_join_video_packets`（65 敘述）

**沒有通過的測試檔**：29 個在 Windows 沒有通過，其中 22 個在 Linux 也沒有通過；多數是測試過期，不等於 29 個缺陷。最近才開始失敗的：`test_puppet_export_hook.py`（1.3.2）、`test_audio_graph_contract.py`（1.3.2）、`test_object_mask_selection_20261204.py`（1.3.0）、`test_export_decode_work.py`（1.3.0）、`test_release_blocker_subtitle_publication.py`（1.2.2）、`test_srt_rescue_regressions.py`（1.2.2）、`test_cover_edit_performance.py`（1.2.2）、`test_moss_recovery_bilingual.py`（1.1.5）

**仍然保留的歷史問題**

- R4（曾正常後來壞掉，0.8.2 起）套用 AI 圖形樣式後，預覽與匯出播的是內建「彈出」，不是樣式自己的動效
- P1（只修好部分情形，1.1.5 起）檔案被防毒或同步軟體短暫占用時，只有工程檔會等待，其他存檔立刻失敗

## 說話人

**高風險檔案**：`studio/studio_speaker_manager.py`（18）、`recognition/speaker_recovery.py`（9）、`studio/studio_speaker_cards.py`（8）、`projects/speaker_organization.py`（6）、`recognition/scoped_voiceprint.py`（5）、`recognition/speaker_strategy.py`（4）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `studio/studio_speaker_manager.py::SpeakerManagerDialog.refresh` | 6 | 48 | 23 | 7 |
| `studio/studio_speaker_cards.py::SpeakerCard.__init__` | 5 | 138 | 4 | 7 |
| `recognition/speaker_recovery.py::apply_candidate_role` | 3 | 105 | 3 | 9 |
| `studio/studio_speaker_manager.py::SpeakerManagerDialog._build_ui` | 10 | 270 | 2 | 7 |
| `studio/studio_speaker_manager.py::SpeakerManagerDialog._sync_name_preview` | 3 | 33 | 4 | 7 |
| `recognition/scoped_voiceprint.py::sample_windows` | 2 | 62 | 3 | 11 |
| `studio/studio_speaker_manager.py::SpeakerManagerDialog.__init__` | 9 | 75 | 2 | 8 |
| `studio/studio_speaker_manager.py::SpeakerManagerDialog._card_data` | 7 | 81 | 2 | 7 |

**主要共同變更模組**（同一項修復同時涉及）：翻譯（2）、匯出（1）、歷史（1）、AI校對（1）、時間軸（1）、UI事件（1）

**歷史修復次數**：7 項，分布在 6 個版本

**回歸類型**：文字保真／最後一步整份失敗（2）、譯文遺失或錯位（2）、匯出內容正確性（1）、狀態誤報（1）、遲到結果或錯誤歸屬（1）、隱藏內容仍輸出或可命中（1）、版面與縮放裁切（1）

**測試缺口**：79 個函式沒有任何測試執行到，54 個只有一個測試檔執行到。最大的幾個：`speaker_embed_worker.py::main`（92 敘述）、`studio/studio_speaker_manager.py::SpeakerManagerDialog._voiceprint_clicked`（77 敘述）、`extract_target_speaker.py::main`（50 敘述）、`recognition/speaker_diarization.py::diarize`（44 敘述）、`register_host_voiceprint.py::main`（43 敘述）

**沒有通過的測試檔**：6 個在 Windows 沒有通過，其中 5 個在 Linux 也沒有通過；多數是測試過期，不等於 6 個缺陷。最近才開始失敗的：`test_speaker_manager_cards.py`（1.2.2）、`test_speaker_board.py`（1.1.4）

**仍然保留的歷史問題**

- 本次沒有證實到仍開著的問題；不代表沒有。

## 音訊

**高風險檔案**：`playback/audio_engine.py`（18）、`playback/audio_graph.py`（11）、`playback/audio_process.py`（9）、`playback/cue_audio_preview.py`（7）、`studio/timeline_track_gain.py`（5）、`playback/audio_envelope.py`（4）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `playback/audio_graph.py::capture_audio_graph` | 9 | 96 | 16 | 359 |
| `playback/cue_audio_preview.py::plan_cue_preview` | 4 | 36 | 5 | 4 |
| `recognition/alignment_audio.py::prepare_audio` | 2 | 44 | 5 | 8 |
| `playback/audio_engine.py::_AudioEngineWorker._emit` | 7 | 24 | 9 | 3 |
| `playback/audio_engine.py::_AudioEngineWorker.synchronize` | 11 | 158 | 2 | 4 |
| `playback/audio_process.py::AudioProcessBridge._ensure` | 6 | 134 | 2 | 82 |
| `playback/audio_process.py::main` | 5 | 116 | 2 | 0 |
| `playback/audio_engine.py::_AudioEngineWorker.__init__` | 5 | 73 | 2 | 10 |

**主要共同變更模組**（同一項修復同時涉及）：播放器（2）、時間軸（2）、AI校對（1）、背景任務（1）、工程格式（1）、匯出（1）

**歷史修復次數**：5 項，分布在 5 個版本

**回歸類型**：時間或位置偏移（2）、播放器準備・暫停・跳轉狀態（1）、審核與列表跳行、視口（1）、文字保真／最後一步整份失敗（1）

**測試缺口**：149 個函式沒有任何測試執行到，306 個只有一個測試檔執行到。最大的幾個：`playback/audio_process.py::main`（116 敘述）、`app/mascot_audio.py::child_main`（109 敘述）、`studio/studio_sound_events.py::show`（65 敘述）、`studio/studio_audio_setup.py::show`（53 敘述）、`media/htdemucs_recording.py::_run_parts`（50 敘述）

**沒有通過的測試檔**：15 個在 Windows 沒有通過，其中 14 個在 Linux 也沒有通過；多數是測試過期，不等於 15 個缺陷。最近才開始失敗的：`test_audio_graph_contract.py`（1.3.2）、`test_owned_audio_tail.py`（1.3.2）、`test_perf_r3_zeroing.py`（1.3.2）、`test_studio_audio_motion.py`（1.3.0）、`test_p9a_r3_stability_motion.py`（1.3.0）、`test_audio_play_start_ack.py`（0.9.51）、`test_p8c_r2_state_audio_provider.py`（0.8.8）、`test_theme_track_audio_feedback.py`（0.8.4）

**仍然保留的歷史問題**

- R9（曾正常後來壞掉，1.3.2 起）沒有聲音的軌，最後一段畫面消失時音量關鍵幀一起不見
- D6（功能第一次出現就有，0.5.0 起）非 1 倍速片段每拉一次邊緣就偏一點，切割後累積漂移 1～3 毫秒
- D10（功能第一次出現就有，1.2.2 起）拆出聲音會改動已鎖定的聲音軌

## 背景任務

**高風險檔案**：`moss_firered_pipeline.py`（38）、`recognition/asr.py`（31）、`local_models/model_workshop.py`（28）、`recognition/pipeline_runtime.py`（24）、`recognition/service.py`（21）、`providers/asr_provider_snapshot.py`（20）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `recognition/streaming_recognition.py::LongMediaPipeline._process` | 10 | 132 | 64 | 0 |
| `recognition/asr.py::_run_isolated_asr_worker` | 17 | 191 | 11 | 9 |
| `providers/llm_config.py::endpoint_from_settings` | 6 | 56 | 29 | 629 |
| `providers/llm_adapter.py::post_chat_completion` | 7 | 129 | 7 | 10 |
| `local_models/model_workshop.py::ModelCard.__init__` | 9 | 164 | 6 | 31 |
| `recognition/asr.py::_api_transcription_rows` | 8 | 131 | 6 | 29 |
| `recognition/recognition_result.py::media_identity_for_task` | 5 | 80 | 8 | 35 |
| `local_models/model_workshop.py::ModelPickerPanel._build` | 7 | 103 | 6 | 10 |

**主要共同變更模組**（同一項修復同時涉及）：時間軸（6）、UI事件（6）、封裝（5）、斷句（3）、快取（3）、工程格式（3）

**歷史修復次數**：49 項，分布在 28 個版本

**回歸類型**：雲端續傳・重試・計費（16）、語言與模型路由（8）、文字保真／最後一步整份失敗（6）、安裝環境・路徑・平台（5）、詞庫與學習規則（5）、操作沒有反應或沒有說明（4）、崩潰與執行緒所有權（3）、遲到結果或錯誤歸屬（3）

**測試缺口**：536 個函式沒有任何測試執行到，786 個只有一個測試檔執行到。最大的幾個：`moss_worker.py::run_windows`（145 敘述）、`recognition/streaming_recognition.py::LongMediaPipeline._process`（132 敘述）、`qwen_aligner_worker.py::main`（96 敘述）、`cohere_asr_worker.py::main`（89 敘述）、`recognition/partial_result.py::build`（88 敘述）

**沒有通過的測試檔**：175 個在 Windows 沒有通過，其中 162 個在 Linux 也沒有通過；多數是測試過期，不等於 175 個缺陷。最近才開始失敗的：`test_long_still_media.py`（1.3.2）、`test_p0_theme_retry_ui.py`（1.3.2）、`test_smart_glossary.py`（1.3.2）、`test_workshop_alignment_state.py`（1.3.1）、`test_optional_components.py`（1.3.1）、`test_ai_actions_page.py`（1.3.1）、`test_workshop_list_layout.py`（1.3.1）、`test_w2e_object_mask_and_tracking.py`（1.3.0）

**仍然保留的歷史問題**

- R3（曾正常後來壞掉，0.8.2 起）Docker／Linux 容器無法啟動，也不能存 API 金鑰
- P1（只修好部分情形，1.1.5 起）檔案被防毒或同步軟體短暫占用時，只有工程檔會等待，其他存檔立刻失敗
- S1（結構問題，1.3.3 起）同一個類別裡重複定義 showEvent，1.3.3 新增的欄位重算不會執行

## UI事件

**高風險檔案**：`app/ui.py`（57）、`studio/studio_ui.py`（43）、`studio/studio_cue_controller.py`（29）、`studio/studio_media_flow.py`（27）、`studio/studio_readiness.py`（26）、`studio/studio_video_flow.py`（25）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `studio/studio_video_flow.py::StudioVideoFlowMixin._sync_video_compositor` | 8 | 148 | 59 | 206 |
| `caption_style/studio_style_controller.py::StudioStyleController._load_style_inspector` | 14 | 210 | 23 | 296 |
| `studio/studio_ui.py::SubtitleStudioPage.project` | 11 | 103 | 61 | 323 |
| `app/ui.py::MainWindow._switch_page` | 10 | 104 | 37 | 13 |
| `caption_style/visual_snapshot.py::build_visual_cue_snapshot` | 16 | 90 | 22 | 297 |
| `studio/studio_video_flow.py::StudioVideoFlowMixin._refresh_video_transform_panel` | 8 | 105 | 23 | 323 |
| `studio/studio_video_flow.py::StudioVideoFlowMixin._multitrack_preview_layers` | 8 | 97 | 17 | 255 |
| `studio/studio_media_flow.py::StudioMediaFlowMixin._open_recognition_sheet` | 17 | 682 | 8 | 4 |

**主要共同變更模組**（同一項修復同時涉及）：背景任務（6）、時間軸（5）、工程格式（5）、AI校對（4）、播放器（3）、斷句（2）

**歷史修復次數**：67 項，分布在 29 個版本

**回歸類型**：版面與縮放裁切（15）、操作沒有反應或沒有說明（9）、視窗幾何與重繪（8）、對話框與下拉生命週期（8）、崩潰與執行緒所有權（7）、快捷鍵語意（6）、工程儲存／開啟失敗（4）、語言與模型路由（3）

**測試缺口**：2732 個函式沒有任何測試執行到，3482 個只有一個測試檔執行到。最大的幾個：`caption_style/studio_style_panel.py::StudioStylePanelMixin._open_style_preset_manager`（288 敘述）、`caption_style/studio_style_panel.py::StudioStylePanelMixin._style_panel`（235 敘述）、`app/bunny_loop_player.py::child_main`（179 敘述）、`app/ui.py::run_desktop_app`（158 敘述）、`studio/studio_lyrics_alignment.py::show`（140 敘述）

**沒有通過的測試檔**：234 個在 Windows 沒有通過，其中 202 個在 Linux 也沒有通過；多數是測試過期，不等於 234 個缺陷。最近才開始失敗的：`test_complete_window_theme.py`（1.3.3）、`test_history_json_page_20261122.py`（1.3.3）、`test_application_presentation.py`（1.3.3）、`test_studio_editing_20261217.py`（1.3.3）、`test_puppet_export_hook.py`（1.3.2）、`test_bunny_harness_p2.py`（1.3.2）、`test_motion_delivery_contract.py`（1.3.2）、`test_round19_live_web_preview.py`（1.3.2）

**已修復的問題**：R1 功能頁切換後存檔失敗（IndexError）（0.8.2 壞掉，0.8.5 修好）

**仍然保留的歷史問題**

- R4（曾正常後來壞掉，0.8.2 起）套用 AI 圖形樣式後，預覽與匯出播的是內建「彈出」，不是樣式自己的動效
- R11（曾正常後來壞掉，1.2.0 起）兔白在對話裡「幫你按一下」後一直推，不會自己停
- R12（曾正常後來壞掉，1.3.0 起）物件遮罩追蹤完成後，結果卡片一閃就沒

## 封裝

**高風險檔案**：`diagnostics/build_identity.py`（17）、`system/environment.py`（9）、`repository_download.py`（8）、`runtime_paths.py`（8）、`system/runtime_registry.py`（7）、`app/updater.py`（6）

**高風險函式**

| 函式 | 改過的版本數 | 敘述 | 呼叫者 | 執行到它的測試檔 |
|---|--:|--:|--:|--:|
| `runtime_paths.py::iter_model_dir_candidates` | 2 | 32 | 11 | 698 |

**主要共同變更模組**（同一項修復同時涉及）：背景任務（5）、匯出（3）、UI事件（2）、快取（1）、播放器（1）、工程格式（1）

**歷史修復次數**：14 項，分布在 13 個版本

**回歸類型**：安裝環境・路徑・平台（9）、播放器準備・暫停・跳轉狀態（1）、版面與縮放裁切（1）、語言與模型路由（1）、工程儲存／開啟失敗（1）、崩潰與執行緒所有權（1）、對話框與下拉生命週期（1）

**測試缺口**：73 個函式沒有任何測試執行到，141 個只有一個測試檔執行到。最大的幾個：`environment_repair.py::main`（30 敘述）、`local_models/macos_model_prepare.py::validate_mlx_model`（29 敘述）、`environment_repair.py::_repair_managed_roles`（28 敘述）、`repository_download.py::main`（24 敘述）、`environment_repair.py::install_role_from_lock`（22 敘述）

**沒有通過的測試檔**：20 個在 Windows 沒有通過，其中 18 個在 Linux 也沒有通過；多數是測試過期，不等於 20 個缺陷。最近才開始失敗的：`test_docker_container.py`（1.3.3）、`test_optional_components.py`（1.3.1）、`test_workshop_list_layout.py`（1.3.1）、`test_macos_desktop_evidence.py`（1.2.2）、`test_ultra_preflight_lock_key.py`（1.2.2）、`test_mfa_modelscope_copy.py`（1.1.0）、`test_macos_runtime_packages.py`（0.9.51）、`test_daily_vad_coverage.py`（0.9.8）

**仍然保留的歷史問題**

- R3（曾正常後來壞掉，0.8.2 起）Docker／Linux 容器無法啟動，也不能存 API 金鑰
