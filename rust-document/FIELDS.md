# Studio 工程欄位與 Document v1 相容矩陣

基準為 7e3c4853b 的 `twobyteasr/projects/studio_project.py` 中全部持久化 dataclass、
`twobyteasr/timeline/studio_edit_sequence.py`、存檔器與 S6 隔離副本。
這份矩陣先定義轉換邊界。欄位可往返不代表已有對應編輯命令。

| 原始物件 | 欄位 | 讀寫規則 |
| --- | --- | --- |
| SubtitleProject | schema_version, project_id, created_at, updated_at | 只接受 schema 1，識別與舊時間戳保留。執行期 revision 和持久化事件另記 |
| SubtitleProject | media, media_pool, video_tracks, audio_tracks, av_track_groups, cues, speakers, styles, edit_sequence | 按下表拆分，穩定 ID 以種類分區，保留陣列次序 |
| SubtitleProject | studio_state, generation_metadata, effects, style_recipes, asr_evidence, glossary_ids, edit_history, render_settings, report_path, original_outputs | 開放式資料，只有下表列出的鍵參與同步。edit_history 與分支歷史各自保留 |
| 存檔器附加 | recognition_evidence_files | version、fields 與所有引用保留，外部證據檔案須另行攜帶 |
| StudioMedia | path, display_name, duration_ms, fingerprint, width, height | 舊主素材資訊，供 info 讀取，與素材池共同保留 |
| MediaAsset | asset_id, canonical_source, duration_ms, display_name, fingerprint, video_metadata, audio_metadata, proxy_identity, offline, relink_state | 素材 ID 對來源路徑，保留探測與串流細節，沒有重新探測 |
| VideoTrack、AudioTrack | id, name, clips, enabled, muted, soloed, locked, z_index, kind | Track 持有 ID、種類、鎖、可見性。clips 拆為 Row。其餘隨軌保留 |
| AudioTrack | linked_video_track_id, stream_ordinal | 跟隨軌與音訊流，普通軌缺省 ordinal 等同 -1，回存保留缺省 |
| AVTrackGroup | id, video_track_id, audio_track_id, linked | 軌道層連結，與個別音軌鎖、片段連結分開 |
| VideoClip、AudioClip | id, asset_id, source_in_ms, source_out_ms, timeline_in_ms, timeline_out_ms, playback_rate, enabled | Row 持有穩定 ID、來源映射、時間、倍率。半開區間，平移保留來源尾點，改長度才重算。enabled 為片段狀態 |
| VideoClip | audio_enabled, transform, effects | 保留原始層級，包括未知效果 |
| VideoTransform | position_x, position_y, scale_x, scale_y, rotation, opacity, anchor_x, anchor_y, fit_mode | 保留整個變換記錄 |
| AudioClip | stream_index, linked_video_clip_id, link_group_id, gain_db | Row 持有連結的影片 ID 和片段增益，保留流號、連結組 |
| StudioCue | id, start_ms, end_ms, text, speaker_id | Row 持有文字、時間、字幕軌。speaker_id 缺省 S00。人工修改同步 manual_caption_text |
| StudioCue | style_id, base_preset_id, effect_id, original_text, evidence_refs, raw_ass_override, appearance_override, appearance_generation, transform | 共享附加記錄，保留原文、證據、樣式代數、雙語圖層與變換 |
| StudioSpeaker | id, name, style_id, color, hidden, is_host, name_color, name_font, name_bold | 以說話者 ID 建字幕軌，保留省略的姓名樣式。hidden 與個別眼睛分開 |
| SubtitleStyle | id, name, font_family, font_size, primary_color, outline_color, outline_width, outline2_color, outline2_width, shadow, bold, italic, underline, back_color, border_style, spacing, alignment, margin_l, margin_r, margin_v, position_x, position_y, scale_x, scale_y, font_style_name, font_weight, font_file, font_face_index, latin_font_family | 完整樣式庫。空座標與零分開 |
| EditSequence | version, video_track_locked, source_path, source_duration_ms, segments, clip_candidates, markers, in_point_ms, out_point_ms, selected_segment_id, danmaku_path, empty_timeline, segment_lineage | 原樣保存未變序列。主軌幾何變更時同步 segments、空狀態、選取與切割血緣，鎖變更同步 video_track_locked |
| VideoSegment | id, source_path, source_in_ms, source_out_ms, timeline_in_ms, timeline_out_ms | 依 ID 與主軌片段對應，來源使用素材池路徑，已有欄位保留 |
| TimelineMarker | id, time_ms, label, kind | 保留標記 |
| HighlightCandidate | id, title, source_in_ms, source_out_ms, score, reason, danmaku_signal, quotes, status, origin, grade, hook, event_summary, clip_reason, context_required, danmaku_evidence, subtitle_evidence, subtitle_context, edit_direction, subtitle_emphasis, risk_notes, category, signal_in_ms, signal_out_ms, context_in_ms, context_out_ms, range_status, source_path, source_duration_ms, evidence, boundary_refs, key_moment_ms, key_moment_ref, user_adjusted, user_confirmed | 保留候選與來源證據 |

## 開放式資料與拒絕邊界

| 路徑 | 相容策略 |
| --- | --- |
| studio_state.editor_branch_journal_v1 | 保存原始 JSON。head 指向 nodes，節點有 parent、time、label、delta、star。渲染投影排除此資料，舊檔輸出保留歷史 |
| studio_state.locked_speakers、subtitle_track_locks、subtitle_track_visibility、speaker_track_order、speaker_roles | 讀取字幕鎖與個別眼睛，保留群組及語言開關；不以影片鎖覆蓋獨立音軌鎖 |
| studio_state.audio_track_gain_db、project_gain_db、audio_keyframes、audio_stem_replacements | 保留軌道與工程增益、包絡 manual/duck 各點 [time_ms, db, interpolation] 及替換來源。未支援重排包絡的幾何操作須拒絕 |
| studio_state.caption_timeline | version、instances、source_archive。原始來源、字級資料、時鐘、證據引用須保留。移位同步顯示時間，無法安全重建的結構操作須拒絕 |
| generation_metadata.translations、translation_records | 譯文及記錄以 cue ID 關聯，無法安全聯動的文字與拆併操作須拒絕 |
| studio_state 其他鍵 | S6 另見 bilingual_mode、clip_transitions、cue_statuses、danmaku_binding、follow_playhead、glossary_proofread_review、initial_subtitle_layout、last_selected_cue、layout、manual_caption_text、media_time_mapping、media_xml_candidates、media_xml_match、mission_plan、playhead_ms、punctuation、scroll_ms、segmentation_review_records、selected_video_track_id、source_monitor、timeline_snap_enabled、timeline_tool、timeline_track_heights、timeline_view、zoom |
| 所有開放式欄位和新鍵 | 隨 schema 1 記錄保留原 JSON 值。保留缺省、null、空集合、任意精度數字及未知巢狀欄位。拒絕與內部欄位衝突的輸入。舊 Python 使用 dataclass 建構時可能不接受新鍵 |

S6 副本共 380,090,078 位元組，舊分支歷史值占 364,121,354 位元組。3 份媒體、V1 149 段、A1 149 段、A2 1 段、478 條現用字幕。caption_timeline 包含 2,645 筆 instances 和 2,634 筆 source_archive，不能只按現用字幕過濾證據。
