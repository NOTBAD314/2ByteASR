# 模組搬移對照表（2026-10-15）

由 `python -X utf8 scripts/module_moves.py table` 從 `scripts/module_moves.json` 產生，不要手改。
按新資料夾分組；檔名加註「改名」的是搬家時一併改了名稱。用途說明見 [程式碼地圖](CODE_MAP.md)。

## `twobyteasr/acceptance/`

驗收與自我檢查腳本：只在明確開啟的驗收／QA 模式下執行，不是產品功能。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/ai_design_call_budget.py` | `twobyteasr/acceptance/ai_design_call_budget.py` |
| `twobyteasr/api_setup_audit.py` | `twobyteasr/acceptance/api_setup_audit.py` |
| `twobyteasr/asr_backends_acceptance_audit.py` | `twobyteasr/acceptance/asr_backends_acceptance_audit.py` |
| `twobyteasr/asr_evidence_audit.py` | `twobyteasr/acceptance/asr_evidence_audit.py` |
| `twobyteasr/audio_graph_acceptance.py` | `twobyteasr/acceptance/audio_graph_acceptance.py` |
| `twobyteasr/audio_output_workflow_audit.py` | `twobyteasr/acceptance/audio_output_workflow_audit.py` |
| `twobyteasr/audio_pcm_audit.py` | `twobyteasr/acceptance/audio_pcm_audit.py` |
| `twobyteasr/balatro_runtime_audit.py` | `twobyteasr/acceptance/balatro_runtime_audit.py` |
| `twobyteasr/bilingual_playback_audit.py` | `twobyteasr/acceptance/bilingual_playback_audit.py` |
| `twobyteasr/blank_project_audit.py` | `twobyteasr/acceptance/blank_project_audit.py` |
| `twobyteasr/caption_boundary_audit.py` | `twobyteasr/acceptance/caption_boundary_audit.py` |
| `twobyteasr/caption_cli_audit.py` | `twobyteasr/acceptance/caption_cli_audit.py` |
| `twobyteasr/caption_provider_selftest.py` | `twobyteasr/acceptance/caption_provider_selftest.py` |
| `twobyteasr/caption_repair_audit.py` | `twobyteasr/acceptance/caption_repair_audit.py` |
| `twobyteasr/caption_runtime_audit.py` | `twobyteasr/acceptance/caption_runtime_audit.py` |
| `twobyteasr/compact_overlap_audit.py` | `twobyteasr/acceptance/compact_overlap_audit.py` |
| `twobyteasr/completion_real_audit.py` | `twobyteasr/acceptance/completion_real_audit.py` |
| `twobyteasr/completion_summary_audit.py` | `twobyteasr/acceptance/completion_summary_audit.py` |
| `twobyteasr/config_audio_fidelity_audit.py` | `twobyteasr/acceptance/config_audio_fidelity_audit.py` |
| `twobyteasr/cover_acceptance_audit.py` | `twobyteasr/acceptance/cover_acceptance_audit.py` |
| `twobyteasr/cover_edit_performance_audit.py` | `twobyteasr/acceptance/cover_edit_performance_audit.py` |
| `twobyteasr/cover_font_selftest.py` | `twobyteasr/acceptance/cover_font_selftest.py` |
| `twobyteasr/cover_frame_audit.py` | `twobyteasr/acceptance/cover_frame_audit.py` |
| `twobyteasr/cover_gimp_audit.py` | `twobyteasr/acceptance/cover_gimp_audit.py` |
| `twobyteasr/cover_performance_audit.py` | `twobyteasr/acceptance/cover_performance_audit.py` |
| `twobyteasr/cover_workflow_audit.py` | `twobyteasr/acceptance/cover_workflow_audit.py` |
| `twobyteasr/ctc_refine_audit.py` | `twobyteasr/acceptance/ctc_refine_audit.py` |
| `twobyteasr/cue_affix_checks_audit.py` | `twobyteasr/acceptance/cue_affix_checks_audit.py` |
| `twobyteasr/cue_boundary_audit.py` | `twobyteasr/acceptance/cue_boundary_audit.py` |
| `twobyteasr/cut_range_frame_audit.py` | `twobyteasr/acceptance/cut_range_frame_audit.py` |
| `twobyteasr/data_roots_audit.py` | `twobyteasr/acceptance/data_roots_audit.py` |
| `twobyteasr/endurance_acceptance_audit.py` | `twobyteasr/acceptance/endurance_acceptance_audit.py` |
| `twobyteasr/export_cancel_audit.py` | `twobyteasr/acceptance/export_cancel_audit.py` |
| `twobyteasr/export_completion_audit.py` | `twobyteasr/acceptance/export_completion_audit.py` |
| `twobyteasr/export_sync_audit.py` | `twobyteasr/acceptance/export_sync_audit.py` |
| `twobyteasr/export_target_audit.py` | `twobyteasr/acceptance/export_target_audit.py` |
| `twobyteasr/external_project_entry_audit.py` | `twobyteasr/acceptance/external_project_entry_audit.py` |
| `twobyteasr/feedback_acceptance_audit.py` | `twobyteasr/acceptance/feedback_acceptance_audit.py` |
| `twobyteasr/five_fix_ui_audit.py` | `twobyteasr/acceptance/five_fix_ui_audit.py` |
| `twobyteasr/full_library_flow_audit.py` | `twobyteasr/acceptance/full_library_flow_audit.py` |
| `twobyteasr/full_library_replay_audit.py` | `twobyteasr/acceptance/full_library_replay_audit.py` |
| `twobyteasr/glossary_chain_apply_audit.py` | `twobyteasr/acceptance/glossary_chain_apply_audit.py` |
| `twobyteasr/glossary_chain_audit.py` | `twobyteasr/acceptance/glossary_chain_audit.py` |
| `twobyteasr/glossary_execution_audit.py` | `twobyteasr/acceptance/glossary_execution_audit.py` |
| `twobyteasr/glossary_input_audit.py` | `twobyteasr/acceptance/glossary_input_audit.py` |
| `twobyteasr/glossary_layout_audit.py` | `twobyteasr/acceptance/glossary_layout_audit.py` |
| `twobyteasr/glossary_live_home_audit.py` | `twobyteasr/acceptance/glossary_live_home_audit.py` |
| `twobyteasr/glossary_live_recheck_audit.py` | `twobyteasr/acceptance/glossary_live_recheck_audit.py` |
| `twobyteasr/glossary_live_resources.py` | `twobyteasr/acceptance/glossary_live_resources.py` |
| `twobyteasr/glossary_manual_case_audit.py` | `twobyteasr/acceptance/glossary_manual_case_audit.py` |
| `twobyteasr/glossary_review_live_guard.py` | `twobyteasr/acceptance/glossary_review_live_guard.py` |
| `twobyteasr/glossary_review_real_audit.py` | `twobyteasr/acceptance/glossary_review_real_audit.py` |
| `twobyteasr/glossary_ui_loop.py` | `twobyteasr/acceptance/glossary_ui_loop.py` |
| `twobyteasr/glossary_update_selftest.py` | `twobyteasr/acceptance/glossary_update_selftest.py` |
| `twobyteasr/gpl_migration_audit.py` | `twobyteasr/acceptance/gpl_migration_audit.py` |
| `twobyteasr/gradient_word_audit.py` | `twobyteasr/acceptance/gradient_word_audit.py` |
| `twobyteasr/home_release_flow_audit.py` | `twobyteasr/acceptance/home_release_flow_audit.py` |
| `twobyteasr/independent_caption_workflow_audit.py` | `twobyteasr/acceptance/independent_caption_workflow_audit.py` |
| `twobyteasr/installer_model_qa.py` | `twobyteasr/acceptance/installer_model_qa.py` |
| `twobyteasr/ja_bilingual_audit.py` | `twobyteasr/acceptance/ja_bilingual_audit.py` |
| `twobyteasr/live_edit_acceptance_audit.py` | `twobyteasr/acceptance/live_edit_acceptance_audit.py` |
| `twobyteasr/localization_audit.py` | `twobyteasr/acceptance/localization_audit.py` |
| `twobyteasr/login_acceptance_probe.py` | `twobyteasr/acceptance/login_acceptance_probe.py` |
| `twobyteasr/login_json_production_audit.py` | `twobyteasr/acceptance/login_json_production_audit.py` |
| `twobyteasr/long_project_acceptance_audit.py` | `twobyteasr/acceptance/long_project_acceptance_audit.py` |
| `twobyteasr/macos_desktop_audit.py` | `twobyteasr/acceptance/macos_desktop_audit.py` |
| `twobyteasr/macos_desktop_evidence.py` | `twobyteasr/acceptance/macos_desktop_evidence.py` |
| `twobyteasr/macos_media_smoke.py` | `twobyteasr/acceptance/macos_media_smoke.py` |
| `twobyteasr/mcp_audit.py` | `twobyteasr/acceptance/mcp_audit.py` |
| `twobyteasr/media_storage_audit.py` | `twobyteasr/acceptance/media_storage_audit.py` |
| `twobyteasr/modal_acceptance_driver.py` | `twobyteasr/acceptance/modal_acceptance_driver.py` |
| `twobyteasr/mosi_loopback.py` | `twobyteasr/acceptance/mosi_loopback.py` |
| `twobyteasr/moss_cue_paging_audit.py` | `twobyteasr/acceptance/moss_cue_paging_audit.py` |
| `twobyteasr/moss_full_context_audit.py` | `twobyteasr/acceptance/moss_full_context_audit.py` |
| `twobyteasr/moss_progress_ui_audit.py` | `twobyteasr/acceptance/moss_progress_ui_audit.py` |
| `twobyteasr/normal_ai_entry_audit.py` | `twobyteasr/acceptance/normal_ai_entry_audit.py` |
| `twobyteasr/offline_audit_io.py` | `twobyteasr/acceptance/offline_audit_io.py` |
| `twobyteasr/onboarding_settings_audit.py` | `twobyteasr/acceptance/onboarding_settings_audit.py` |
| `twobyteasr/optional_models_audit.py` | `twobyteasr/acceptance/optional_models_audit.py` |
| `twobyteasr/optional_models_headed_audit.py` | `twobyteasr/acceptance/optional_models_headed_audit.py` |
| `twobyteasr/overlap_review_real_audit.py` | `twobyteasr/acceptance/overlap_review_real_audit.py` |
| `twobyteasr/p62_regression_audit.py` | `twobyteasr/acceptance/p62_regression_audit.py` |
| `twobyteasr/p64_runtime_audit.py` | `twobyteasr/acceptance/p64_runtime_audit.py` |
| `twobyteasr/p74d_runtime_audit.py` | `twobyteasr/acceptance/p74d_runtime_audit.py` |
| `twobyteasr/p8a_r1_runtime_audit.py` | `twobyteasr/acceptance/p8a_r1_runtime_audit.py` |
| `twobyteasr/p9a_r1_packaged_audit.py` | `twobyteasr/acceptance/p9a_r1_packaged_audit.py` |
| `twobyteasr/perf_pages_audit.py` | `twobyteasr/acceptance/perf_pages_audit.py` |
| `twobyteasr/perf_recognition_audit.py` | `twobyteasr/acceptance/perf_recognition_audit.py` |
| `twobyteasr/perf_regression_audit.py` | `twobyteasr/acceptance/perf_regression_audit.py` |
| `twobyteasr/persisted_layout_audit.py` | `twobyteasr/acceptance/persisted_layout_audit.py` |
| `twobyteasr/pipeline_acceptance_audit.py` | `twobyteasr/acceptance/pipeline_acceptance_audit.py` |
| `twobyteasr/playback_audit_selftest.py` | `twobyteasr/acceptance/playback_audit_selftest.py` |
| `twobyteasr/playback_performance_audit.py` | `twobyteasr/acceptance/playback_performance_audit.py` |
| `twobyteasr/playback_tail_audit.py` | `twobyteasr/acceptance/playback_tail_audit.py` |
| `twobyteasr/preset_export_audit.py` | `twobyteasr/acceptance/preset_export_audit.py` |
| `twobyteasr/primary_native_home_audit.py` | `twobyteasr/acceptance/primary_native_home_audit.py` |
| `twobyteasr/product_brand_audit.py` | `twobyteasr/acceptance/product_brand_audit.py` |
| `twobyteasr/project36_repair_audit.py` | `twobyteasr/acceptance/project36_repair_audit.py` |
| `twobyteasr/project_entity_confirmation_audit.py` | `twobyteasr/acceptance/project_entity_confirmation_audit.py` |
| `twobyteasr/project_isolation_audit.py` | `twobyteasr/acceptance/project_isolation_audit.py` |
| `twobyteasr/proofread_open_audit.py` | `twobyteasr/acceptance/proofread_open_audit.py` |
| `twobyteasr/proofread_workspace_audit.py` | `twobyteasr/acceptance/proofread_workspace_audit.py` |
| `twobyteasr/provider_acceptance_audit.py` | `twobyteasr/acceptance/provider_acceptance_audit.py` |
| `twobyteasr/r31_stroke_probe.py` | `twobyteasr/acceptance/r31_stroke_probe.py` |
| `twobyteasr/r5_repair_acceptance_audit.py` | `twobyteasr/acceptance/r5_repair_acceptance_audit.py` |
| `twobyteasr/razor_split_audit.py` | `twobyteasr/acceptance/razor_split_audit.py` |
| `twobyteasr/real_correction_copy_audit.py` | `twobyteasr/acceptance/real_correction_copy_audit.py` |
| `twobyteasr/real_glossary_repair_audit.py` | `twobyteasr/acceptance/real_glossary_repair_audit.py` |
| `twobyteasr/real_storage_after_audit.py` | `twobyteasr/acceptance/real_storage_after_audit.py` |
| `twobyteasr/recognition_correctness_audit.py` | `twobyteasr/acceptance/recognition_correctness_audit.py` |
| `twobyteasr/recognition_delivery_audit.py` | `twobyteasr/acceptance/recognition_delivery_audit.py` |
| `twobyteasr/recovery_acceptance_audit.py` | `twobyteasr/acceptance/recovery_acceptance_audit.py` |
| `twobyteasr/recovery_audio_session_audit.py` | `twobyteasr/acceptance/recovery_audio_session_audit.py` |
| `twobyteasr/recovery_theme_audit.py` | `twobyteasr/acceptance/recovery_theme_audit.py` |
| `twobyteasr/release_blocker_audit.py` | `twobyteasr/acceptance/release_blocker_audit.py` |
| `twobyteasr/reliability_acceptance_audit.py` | `twobyteasr/acceptance/reliability_acceptance_audit.py` |
| `twobyteasr/removed_models_audit.py` | `twobyteasr/acceptance/removed_models_audit.py` |
| `twobyteasr/review_window_audit.py` | `twobyteasr/acceptance/review_window_audit.py` |
| `twobyteasr/runtime_fixes_audit.py` | `twobyteasr/acceptance/runtime_fixes_audit.py` |
| `twobyteasr/selection_geometry_audit.py` | `twobyteasr/acceptance/selection_geometry_audit.py` |
| `twobyteasr/selection_transitions_workflow_audit.py` | `twobyteasr/acceptance/selection_transitions_workflow_audit.py` |
| `twobyteasr/short_closeout_audit.py` | `twobyteasr/acceptance/short_closeout_audit.py` |
| `twobyteasr/single_track_recognition_audit.py` | `twobyteasr/acceptance/single_track_recognition_audit.py` |
| `twobyteasr/six_fixes_audit.py` | `twobyteasr/acceptance/six_fixes_audit.py` |
| `twobyteasr/speaker_roles_audit.py` | `twobyteasr/acceptance/speaker_roles_audit.py` |
| `twobyteasr/speaker_workflow_audit.py` | `twobyteasr/acceptance/speaker_workflow_audit.py` |
| `twobyteasr/stage9_acceptance_audit.py` | `twobyteasr/acceptance/stage9_acceptance_audit.py` |
| `twobyteasr/state_ownership_audit.py` | `twobyteasr/acceptance/state_ownership_audit.py` |
| `twobyteasr/storage_media_relink_audit.py` | `twobyteasr/acceptance/storage_media_relink_audit.py` |
| `twobyteasr/storage_settings_audit.py` | `twobyteasr/acceptance/storage_settings_audit.py` |
| `twobyteasr/studio_acceptance_audit.py` | `twobyteasr/acceptance/studio_acceptance_audit.py` |
| `twobyteasr/studio_multisource_audit.py` | `twobyteasr/acceptance/studio_multisource_audit.py` |
| `twobyteasr/studio_polish_acceptance_audit.py` | `twobyteasr/acceptance/studio_polish_acceptance_audit.py` |
| `twobyteasr/studio_seven_issues_audit.py` | `twobyteasr/acceptance/studio_seven_issues_audit.py` |
| `twobyteasr/support_entry_audit.py` | `twobyteasr/acceptance/support_entry_audit.py` |
| `twobyteasr/terminology_effective_audit.py` | `twobyteasr/acceptance/terminology_effective_audit.py` |
| `twobyteasr/terminology_effective_studio_audit.py` | `twobyteasr/acceptance/terminology_effective_studio_audit.py` |
| `twobyteasr/terminology_polish_audit.py` | `twobyteasr/acceptance/terminology_polish_audit.py` |
| `twobyteasr/theme_draft_acceptance_audit.py` | `twobyteasr/acceptance/theme_draft_acceptance_audit.py` |
| `twobyteasr/theme_gallery_audit.py` | `twobyteasr/acceptance/theme_gallery_audit.py` |
| `twobyteasr/theme_usability_audit.py` | `twobyteasr/acceptance/theme_usability_audit.py` |
| `twobyteasr/timeline_delivery_audit.py` | `twobyteasr/acceptance/timeline_delivery_audit.py` |
| `twobyteasr/timeline_edit_audit.py` | `twobyteasr/acceptance/timeline_edit_audit.py` |
| `twobyteasr/timeline_sync_audit.py` | `twobyteasr/acceptance/timeline_sync_audit.py` |
| `twobyteasr/toolbar_scope_audit.py` | `twobyteasr/acceptance/toolbar_scope_audit.py` |
| `twobyteasr/tour_motion_audit.py` | `twobyteasr/acceptance/tour_motion_audit.py` |
| `twobyteasr/ui_polish_audit.py` | `twobyteasr/acceptance/ui_polish_audit.py` |
| `twobyteasr/unified_studio_audit.py` | `twobyteasr/acceptance/unified_studio_audit.py` |
| `twobyteasr/update_flow_audit.py` | `twobyteasr/acceptance/update_flow_audit.py` |
| `twobyteasr/upgrade_data_probe.py` | `twobyteasr/acceptance/upgrade_data_probe.py` |
| `twobyteasr/user_acceptance_audit.py` | `twobyteasr/acceptance/user_acceptance_audit.py` |
| `twobyteasr/user_feedback_editor_audit.py` | `twobyteasr/acceptance/user_feedback_editor_audit.py` |
| `twobyteasr/user_feedback_r3_audit.py` | `twobyteasr/acceptance/user_feedback_r3_audit.py` |
| `twobyteasr/visible_pixel_probe.py` | `twobyteasr/acceptance/visible_pixel_probe.py` |
| `twobyteasr/visible_playback_audit.py` | `twobyteasr/acceptance/visible_playback_audit.py` |
| `twobyteasr/web_clock_acceptance_audit.py` | `twobyteasr/acceptance/web_clock_acceptance_audit.py` |
| `twobyteasr/window_audit.py` | `twobyteasr/acceptance/window_audit.py` |
| `twobyteasr/window_proofread_audit.py` | `twobyteasr/acceptance/window_proofread_audit.py` |
| `twobyteasr/windows_file_workflow_audit.py` | `twobyteasr/acceptance/windows_file_workflow_audit.py` |
| `twobyteasr/workflow_acceptance_audit.py` | `twobyteasr/acceptance/workflow_acceptance_audit.py` |
| `twobyteasr/workflow_glossary_selection_audit.py` | `twobyteasr/acceptance/workflow_glossary_selection_audit.py` |
| `twobyteasr/workflow_sustained_audio_audit.py` | `twobyteasr/acceptance/workflow_sustained_audio_audit.py` |
| `twobyteasr/workshop_download_audit.py` | `twobyteasr/acceptance/workshop_download_audit.py` |
| `twobyteasr/workshop_playhead_audit.py` | `twobyteasr/acceptance/workshop_playhead_audit.py` |

## `twobyteasr/app/`

主視窗與程式外殼：首頁、進度頁、完成頁、新手教學、設定對話框、更新與單一實例。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/application_settings.py` | `twobyteasr/app/application_settings.py` |
| `twobyteasr/application_settings_ui.py` | `twobyteasr/app/application_settings_ui.py` |
| `twobyteasr/completion_retry.py` | `twobyteasr/app/completion_retry.py` |
| `twobyteasr/completion_retry_ui.py` | `twobyteasr/app/completion_retry_ui.py` |
| `twobyteasr/completion_summary.py` | `twobyteasr/app/completion_summary.py` |
| `twobyteasr/completion_widgets.py` | `twobyteasr/app/completion_widgets.py` |
| `twobyteasr/desktop_intake.py` | `twobyteasr/app/desktop_intake.py` |
| `twobyteasr/execution_process_view.py` | `twobyteasr/app/execution_process_view.py` |
| `twobyteasr/external_open.py` | `twobyteasr/app/external_open.py` |
| `twobyteasr/feature_search.py` | `twobyteasr/app/feature_search.py` |
| `twobyteasr/guide_steps.py` | `twobyteasr/app/guide_steps.py` |
| `twobyteasr/home_script_match.py` | `twobyteasr/app/home_script_match.py` |
| `twobyteasr/home_studio_entry.py` | `twobyteasr/app/home_studio_entry.py` |
| `twobyteasr/home_tour.py` | `twobyteasr/app/home_tour.py` |
| `twobyteasr/home_widgets.py` | `twobyteasr/app/home_widgets.py` |
| `twobyteasr/lazy_pages.py` | `twobyteasr/app/lazy_pages.py` |
| `twobyteasr/license_documents.py` | `twobyteasr/app/license_documents.py` |
| `twobyteasr/main_ui_branding.py` | `twobyteasr/app/main_ui_branding.py` |
| `twobyteasr/main_ui_helpers.py` | `twobyteasr/app/main_ui_helpers.py` |
| `twobyteasr/onboarding.py` | `twobyteasr/app/onboarding.py` |
| `twobyteasr/progress_model.py` | `twobyteasr/app/progress_model.py` |
| `twobyteasr/progress_widgets.py` | `twobyteasr/app/progress_widgets.py` |
| `twobyteasr/quick_setup.py` | `twobyteasr/app/quick_setup.py` |
| `twobyteasr/recognition_status_text.py` | `twobyteasr/app/recognition_status_text.py` |
| `twobyteasr/sample_project.py` | `twobyteasr/app/sample_project.py` |
| `twobyteasr/single_instance.py` | `twobyteasr/app/single_instance.py` |
| `twobyteasr/support_entry.py` | `twobyteasr/app/support_entry.py` |
| `twobyteasr/teach_hints.py` | `twobyteasr/app/teach_hints.py` |
| `twobyteasr/ui.py` | `twobyteasr/app/ui.py` |
| `twobyteasr/ui_recognition.py` | `twobyteasr/app/ui_recognition.py` |
| `twobyteasr/ui_zoom.py` | `twobyteasr/app/ui_zoom.py` |
| `twobyteasr/update_manifest.py` | `twobyteasr/app/update_manifest.py` |
| `twobyteasr/updater.py` | `twobyteasr/app/updater.py` |
| `twobyteasr/window_constraints.py` | `twobyteasr/app/window_constraints.py` |

## `twobyteasr/caption_design/`

AI 字幕設計：網頁主題（HTML/CSS 字幕皮膚）的生成、候選、修訂與素材語彙。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/ai_design_adapter.py` | `twobyteasr/caption_design/ai_design_adapter.py` |
| `twobyteasr/art_direction.py` | `twobyteasr/caption_design/art_direction.py` |
| `twobyteasr/artwork_recovery.py` | `twobyteasr/caption_design/artwork_recovery.py` |
| `twobyteasr/authored_generation.py` | `twobyteasr/caption_design/authored_generation.py` |
| `twobyteasr/authored_html.py` | `twobyteasr/caption_design/authored_html.py` |
| `twobyteasr/authored_keyframe_review.py` | `twobyteasr/caption_design/authored_keyframe_review.py` |
| `twobyteasr/authored_motion_review.py` | `twobyteasr/caption_design/authored_motion_review.py` |
| `twobyteasr/authored_partial.py` | `twobyteasr/caption_design/authored_partial.py` |
| `twobyteasr/authored_preview.py` | `twobyteasr/caption_design/authored_preview.py` |
| `twobyteasr/authored_prompt.py` | `twobyteasr/caption_design/authored_prompt.py` |
| `twobyteasr/authored_repair.py` | `twobyteasr/caption_design/authored_repair.py` |
| `twobyteasr/authored_theme_contract.py` | `twobyteasr/caption_design/authored_theme_contract.py` |
| `twobyteasr/authored_visual_revision.py` | `twobyteasr/caption_design/authored_visual_revision.py` |
| `twobyteasr/candidate_attempt.py` | `twobyteasr/caption_design/candidate_attempt.py` |
| `twobyteasr/candidate_controls.py` | `twobyteasr/caption_design/candidate_controls.py` |
| `twobyteasr/candidate_preview_player.py` | `twobyteasr/caption_design/candidate_preview_player.py` |
| `twobyteasr/candidate_scheduler.py` | `twobyteasr/caption_design/candidate_scheduler.py` |
| `twobyteasr/caption_card_ui.py` | `twobyteasr/caption_design/caption_card_ui.py` |
| `twobyteasr/caption_components.py` | `twobyteasr/caption_design/caption_components.py` |
| `twobyteasr/caption_creative_pipeline.py` | `twobyteasr/caption_design/caption_creative_pipeline.py` |
| `twobyteasr/caption_design_trials.py` | `twobyteasr/caption_design/caption_design_trials.py` |
| `twobyteasr/caption_effects.py` | `twobyteasr/caption_design/caption_effects.py` |
| `twobyteasr/caption_ice.py` | `twobyteasr/caption_design/caption_ice.py` |
| `twobyteasr/caption_ice_legacy.py` | `twobyteasr/caption_design/caption_ice_legacy.py` |
| `twobyteasr/caption_living_motion.py` | `twobyteasr/caption_design/caption_living_motion.py` |
| `twobyteasr/caption_material_direction.py` | `twobyteasr/caption_design/caption_material_direction.py` |
| `twobyteasr/caption_noita.py` | `twobyteasr/caption_design/caption_noita.py` |
| `twobyteasr/caption_reference_catalog.py` | `twobyteasr/caption_design/caption_reference_catalog.py` |
| `twobyteasr/caption_reference_search.py` | `twobyteasr/caption_design/caption_reference_search.py` |
| `twobyteasr/caption_style_reference.py` | `twobyteasr/caption_design/caption_style_reference.py` |
| `twobyteasr/caption_surfaces.py` | `twobyteasr/caption_design/caption_surfaces.py` |
| `twobyteasr/caption_type_effects.py` | `twobyteasr/caption_design/caption_type_effects.py` |
| `twobyteasr/composed_text_probe.py` | `twobyteasr/caption_design/composed_text_probe.py` |
| `twobyteasr/design_guidance.py` | `twobyteasr/caption_design/design_guidance.py` |
| `twobyteasr/design_progress.py` | `twobyteasr/caption_design/design_progress.py` |
| `twobyteasr/design_recovery.py` | `twobyteasr/caption_design/design_recovery.py` |
| `twobyteasr/design_task_budget.py` | `twobyteasr/caption_design/design_task_budget.py` |
| `twobyteasr/design_timing.py` | `twobyteasr/caption_design/design_timing.py` |
| `twobyteasr/material_contract.py` | `twobyteasr/caption_design/material_contract.py` |
| `twobyteasr/motion_ownership.py` | `twobyteasr/caption_design/motion_ownership.py` |
| `twobyteasr/motion_spec_repair.py` | `twobyteasr/caption_design/motion_spec_repair.py` |
| `twobyteasr/pixel_motion.py` | `twobyteasr/caption_design/pixel_motion.py` |
| `twobyteasr/saved_theme_tasks.py` | `twobyteasr/caption_design/saved_theme_tasks.py` |
| `twobyteasr/source_artifact.py` | `twobyteasr/caption_design/source_artifact.py` |
| `twobyteasr/studio_ai.py` | `twobyteasr/caption_design/studio_ai.py` |
| `twobyteasr/studio_theme_draft.py` | `twobyteasr/caption_design/studio_theme_draft.py` |
| `twobyteasr/studio_web_theme_browser.py` | `twobyteasr/caption_design/studio_web_theme_browser.py` |
| `twobyteasr/studio_web_theme_workshop.py` | `twobyteasr/caption_design/studio_web_theme_workshop.py` |
| `twobyteasr/theme_application_ui.py` | `twobyteasr/caption_design/theme_application_ui.py` |
| `twobyteasr/theme_art_direction_v2.py` | `twobyteasr/caption_design/theme_art_direction_v2.py` |
| `twobyteasr/theme_concept_dialog.py` | `twobyteasr/caption_design/theme_concept_dialog.py` |
| `twobyteasr/theme_design_preservation.py` | `twobyteasr/caption_design/theme_design_preservation.py` |
| `twobyteasr/theme_design_spec_v3.py` | `twobyteasr/caption_design/theme_design_spec_v3.py` |
| `twobyteasr/theme_direction_preview.py` | `twobyteasr/caption_design/theme_direction_preview.py` |
| `twobyteasr/theme_dom.py` | `twobyteasr/caption_design/theme_dom.py` |
| `twobyteasr/theme_draft.py` | `twobyteasr/caption_design/theme_draft.py` |
| `twobyteasr/theme_generation_policy.py` | `twobyteasr/caption_design/theme_generation_policy.py` |
| `twobyteasr/theme_local_polish.py` | `twobyteasr/caption_design/theme_local_polish.py` |
| `twobyteasr/theme_metadata.py` | `twobyteasr/caption_design/theme_metadata.py` |
| `twobyteasr/theme_motion.py` | `twobyteasr/caption_design/theme_motion.py` |
| `twobyteasr/theme_revision_constraints.py` | `twobyteasr/caption_design/theme_revision_constraints.py` |
| `twobyteasr/theme_texture_resource.py` | `twobyteasr/caption_design/theme_texture_resource.py` |
| `twobyteasr/theme_visual_bounds.py` | `twobyteasr/caption_design/theme_visual_bounds.py` |
| `twobyteasr/visual_design_graph.py` | `twobyteasr/caption_design/visual_design_graph.py` |
| `twobyteasr/web_theme.py` | `twobyteasr/caption_design/web_theme.py` |
| `twobyteasr/web_theme_compiler.py` | `twobyteasr/caption_design/web_theme_compiler.py` |
| `twobyteasr/web_theme_fonts.py` | `twobyteasr/caption_design/web_theme_fonts.py` |

## `twobyteasr/caption_style/`

字幕外觀（手動）：樣式配方與預設、字型、效果 DSL、動效庫、套用到每條字幕的樣式解析。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/balatro_theme.py` | `twobyteasr/caption_style/balatro_theme.py` |
| `twobyteasr/bilingual_layout.py` | `twobyteasr/caption_style/bilingual_layout.py` |
| `twobyteasr/caption_text_layout.py` | `twobyteasr/caption_style/caption_text_layout.py` |
| `twobyteasr/effect_dsl.py` | `twobyteasr/caption_style/effect_dsl.py` |
| `twobyteasr/font_metadata.py` | `twobyteasr/caption_style/font_metadata.py` |
| `twobyteasr/font_system.py` | `twobyteasr/caption_style/font_system.py` |
| `twobyteasr/local_subtitle_theme.py` | `twobyteasr/caption_style/local_subtitle_theme.py` |
| `twobyteasr/motion_library.py` | `twobyteasr/caption_style/motion_library.py` |
| `twobyteasr/resolved_caption_style.py` | `twobyteasr/caption_style/resolved_caption_style.py` |
| `twobyteasr/studio_fill_editors.py` | `twobyteasr/caption_style/studio_fill_editors.py` |
| `twobyteasr/studio_font_combo.py` | `twobyteasr/caption_style/studio_font_combo.py` |
| `twobyteasr/studio_fonts.py` | `twobyteasr/caption_style/studio_fonts.py` |
| `twobyteasr/studio_motion_browser.py` | `twobyteasr/caption_style/studio_motion_browser.py` |
| `twobyteasr/studio_style_controller.py` | `twobyteasr/caption_style/studio_style_controller.py` |
| `twobyteasr/studio_style_panel.py` | `twobyteasr/caption_style/studio_style_panel.py` |
| `twobyteasr/studio_style_widgets.py` | `twobyteasr/caption_style/studio_style_widgets.py` |
| `twobyteasr/style_library.py` | `twobyteasr/caption_style/style_library.py` |
| `twobyteasr/style_presets.py` | `twobyteasr/caption_style/style_presets.py` |
| `twobyteasr/style_recipe.py` | `twobyteasr/caption_style/style_recipe.py` |
| `twobyteasr/style_resolution.py` | `twobyteasr/caption_style/style_resolution.py` |
| `twobyteasr/subtitle_stacking.py` | `twobyteasr/caption_style/subtitle_stacking.py` |
| `twobyteasr/visual_snapshot.py` | `twobyteasr/caption_style/visual_snapshot.py` |
| `twobyteasr/web_placement.py` | `twobyteasr/caption_style/web_placement.py` |

## `twobyteasr/cover/`

封面編輯：封面文件、畫布、PSD／GIMP 範本與輸出。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/cover_canvas.py` | `twobyteasr/cover/cover_canvas.py` |
| `twobyteasr/cover_document.py` | `twobyteasr/cover/cover_document.py` |
| `twobyteasr/cover_editor.py` | `twobyteasr/cover/cover_editor.py` |
| `twobyteasr/cover_font_picker.py` | `twobyteasr/cover/cover_font_picker.py` |
| `twobyteasr/cover_gimp.py` | `twobyteasr/cover/cover_gimp.py` |
| `twobyteasr/cover_gimp_library.py` | `twobyteasr/cover/cover_gimp_library.py` |
| `twobyteasr/cover_gimp_psd.py` | `twobyteasr/cover/cover_gimp_psd.py` |
| `twobyteasr/cover_gimp_runtime.py` | `twobyteasr/cover/cover_gimp_runtime.py` |
| `twobyteasr/cover_gimp_workbench.py` | `twobyteasr/cover/cover_gimp_workbench.py` |
| `twobyteasr/cover_label.py` | `twobyteasr/cover/cover_label.py` |
| `twobyteasr/cover_library.py` | `twobyteasr/cover/cover_library.py` |
| `twobyteasr/cover_local_library.py` | `twobyteasr/cover/cover_local_library.py` |
| `twobyteasr/cover_photopea.py` | `twobyteasr/cover/cover_photopea.py` |
| `twobyteasr/cover_psd.py` | `twobyteasr/cover/cover_psd.py` |
| `twobyteasr/cover_render.py` | `twobyteasr/cover/cover_render.py` |
| `twobyteasr/cover_samples.py` | `twobyteasr/cover/cover_samples.py` |
| `twobyteasr/cover_studio.py` | `twobyteasr/cover/cover_studio.py` |
| `twobyteasr/cover_templates_ui.py` | `twobyteasr/cover/cover_templates_ui.py` |
| `twobyteasr/cover_workbench.py` | `twobyteasr/cover/cover_workbench.py` |

## `twobyteasr/design/`

軟體本身的外觀與共用控制項：主題與配色、QSS、圖示、字型層級、介面動效。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/color_picker.py` | `twobyteasr/design/color_picker.py` |
| `twobyteasr/elided_label.py` | `twobyteasr/design/elided_label.py` |
| `twobyteasr/main_ui_dialogs.py` | `twobyteasr/design/main_ui_dialogs.py` |
| `twobyteasr/main_ui_popup.py` | `twobyteasr/design/main_ui_popup.py` |
| `twobyteasr/main_ui_theme.py` | `twobyteasr/design/main_ui_theme.py` |
| `twobyteasr/qss_retheme.py` | `twobyteasr/design/qss_retheme.py` |
| `twobyteasr/studio_theme.py` | `twobyteasr/design/studio_theme.py` |
| `twobyteasr/theme_gallery.py` | `twobyteasr/design/theme_gallery.py` |
| `twobyteasr/theme_manager.py` | `twobyteasr/design/theme_manager.py` |
| `twobyteasr/themed_icons.py` | `twobyteasr/design/themed_icons.py` |
| `twobyteasr/timeline_theme.py` | `twobyteasr/design/timeline_theme.py` |
| `twobyteasr/typography.py` | `twobyteasr/design/typography.py` |
| `twobyteasr/ui_motion.py` | `twobyteasr/design/ui_motion.py` |
| `twobyteasr/ui_navigation.py` | `twobyteasr/design/ui_navigation.py` |
| `twobyteasr/ui_theme.py` | `twobyteasr/design/ui_theme.py` |
| `twobyteasr/ui_widgets.py` | `twobyteasr/design/ui_widgets.py` |
| `twobyteasr/widget_teardown.py` | `twobyteasr/design/widget_teardown.py` |

## `twobyteasr/diagnostics/`

不改變行為的觀測：啟動與延遲追蹤、卡頓監看、程序紀錄、建置身分、診斷報告。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/audio_diagnostic_marker.py` | `twobyteasr/diagnostics/audio_diagnostic_marker.py` |
| `twobyteasr/build_identity.py` | `twobyteasr/diagnostics/build_identity.py` |
| `twobyteasr/data_roots_inspect.py` | `twobyteasr/diagnostics/data_roots_inspect.py` |
| `twobyteasr/diagnostics_report.py` | `twobyteasr/diagnostics/diagnostics_report.py` |
| `twobyteasr/gui_performance.py` | `twobyteasr/diagnostics/gui_performance.py` |
| `twobyteasr/gui_stall_watchdog.py` | `twobyteasr/diagnostics/gui_stall_watchdog.py` |
| `twobyteasr/playback_probe.py` | `twobyteasr/diagnostics/playback_probe.py` |
| `twobyteasr/process_diagnostics.py` | `twobyteasr/diagnostics/process_diagnostics.py` |
| `twobyteasr/runtime_trace.py` | `twobyteasr/diagnostics/runtime_trace.py` |
| `twobyteasr/startup_trace.py` | `twobyteasr/diagnostics/startup_trace.py` |
| `twobyteasr/studio_debug_probe.py` | `twobyteasr/diagnostics/studio_debug_probe.py` |

## `twobyteasr/exports/`

匯出：字幕檔、壓制成片、單幀、音訊混音，以及匯出工作區與完成頁匯出。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/audio_export.py` | `twobyteasr/exports/audio_export.py` |
| `twobyteasr/completion_export.py` | `twobyteasr/exports/completion_export.py` |
| `twobyteasr/export_affix.py` | `twobyteasr/exports/export_affix.py` |
| `twobyteasr/export_bitrate.py` | `twobyteasr/exports/export_bitrate.py` |
| `twobyteasr/export_filtergraph.py` | `twobyteasr/exports/export_filtergraph.py` |
| `twobyteasr/export_media.py` | `twobyteasr/exports/export_media.py` |
| `twobyteasr/export_notification.py` | `twobyteasr/exports/export_notification.py` |
| `twobyteasr/export_preferences.py` | `twobyteasr/exports/export_preferences.py` |
| `twobyteasr/export_presets.py` | `twobyteasr/exports/export_presets.py` |
| `twobyteasr/export_preview.py` | `twobyteasr/exports/export_preview.py` |
| `twobyteasr/export_progress.py` | `twobyteasr/exports/export_progress.py` |
| `twobyteasr/export_run_log.py` | `twobyteasr/exports/export_run_log.py` |
| `twobyteasr/export_success.py` | `twobyteasr/exports/export_success.py` |
| `twobyteasr/export_timeline.py` | `twobyteasr/exports/export_timeline.py` |
| `twobyteasr/export_validation.py` | `twobyteasr/exports/export_validation.py` |
| `twobyteasr/frame_export.py` | `twobyteasr/exports/frame_export.py` |
| `twobyteasr/frame_export_ui.py` | `twobyteasr/exports/frame_export_ui.py` |
| `twobyteasr/preset_application.py` | `twobyteasr/exports/preset_application.py` |
| `twobyteasr/static_caption_contract.py` | `twobyteasr/exports/static_caption_contract.py` |
| `twobyteasr/static_caption_export.py` | `twobyteasr/exports/static_caption_export.py` |
| `twobyteasr/studio_export_ui.py` | `twobyteasr/exports/studio_export_ui.py` |
| `twobyteasr/studio_render.py` | `twobyteasr/exports/studio_render.py` |
| `twobyteasr/studio_render_queue.py` | `twobyteasr/exports/studio_render_queue.py` |
| `twobyteasr/studio_render_ui.py` | `twobyteasr/exports/studio_render_ui.py` |
| `twobyteasr/studio_subtitle_export.py` | `twobyteasr/exports/studio_subtitle_export.py` |
| `twobyteasr/timeline_media.py` | `twobyteasr/exports/timeline_media.py` |
| `twobyteasr/video_export.py` | `twobyteasr/exports/video_export.py` |

## `twobyteasr/glossary/`

詞庫（術語庫）：資料、匯入、查詢與啟用、建庫與學習、詞庫校對與批量替換。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/domain_terms.py` | `twobyteasr/glossary/domain_terms.py` |
| `twobyteasr/glossary_binding.py` | `twobyteasr/glossary/glossary_binding.py` |
| `twobyteasr/glossary_build.py` | `twobyteasr/glossary/glossary_build.py` |
| `twobyteasr/glossary_diagnostics.py` | `twobyteasr/glossary/glossary_diagnostics.py` |
| `twobyteasr/glossary_execution.py` | `twobyteasr/glossary/glossary_execution.py` |
| `twobyteasr/glossary_fullflow.py` | `twobyteasr/glossary/glossary_fullflow.py` |
| `twobyteasr/glossary_input.py` | `twobyteasr/glossary/glossary_input.py` |
| `twobyteasr/glossary_learning.py` | `twobyteasr/glossary/glossary_learning.py` |
| `twobyteasr/glossary_outcome.py` | `twobyteasr/glossary/glossary_outcome.py` |
| `twobyteasr/glossary_proofread.py` | `twobyteasr/glossary/glossary_proofread.py` |
| `twobyteasr/glossary_skill.py` | `twobyteasr/glossary/glossary_skill.py` |
| `twobyteasr/glossary_skill_ui.py` | `twobyteasr/glossary/glossary_skill_ui.py` |
| `twobyteasr/glossary_sources.py` | `twobyteasr/glossary/glossary_sources.py` |
| `twobyteasr/glossary_task_manager.py` | `twobyteasr/glossary/glossary_task_manager.py` |
| `twobyteasr/glossary_write_feedback.py` | `twobyteasr/glossary/glossary_write_feedback.py` |
| `twobyteasr/main_ui_glossary.py` | `twobyteasr/glossary/main_ui_glossary.py` |
| `twobyteasr/main_ui_smart_glossary.py` | `twobyteasr/glossary/main_ui_smart_glossary.py` |
| `twobyteasr/minecraft_catalogs.py` | `twobyteasr/glossary/minecraft_catalogs.py` |
| `twobyteasr/project_entity_confirmations.py` | `twobyteasr/glossary/project_entity_confirmations.py` |
| `twobyteasr/smart_glossary.py` | `twobyteasr/glossary/smart_glossary.py` |
| `twobyteasr/studio_glossary_review.py` | `twobyteasr/glossary/studio_glossary_review.py` |
| `twobyteasr/studio_glossary_service.py` | `twobyteasr/glossary/studio_glossary_service.py` |
| `twobyteasr/term_constants.py` | `twobyteasr/glossary/term_constants.py` |
| `twobyteasr/terminology.py` | `twobyteasr/glossary/terminology.py` |
| `twobyteasr/terminology_retrieval.py` | `twobyteasr/glossary/terminology_retrieval.py` |
| `twobyteasr/terminology_support.py` | `twobyteasr/glossary/terminology_support.py` |

## `twobyteasr/local_mcp/`

本機 MCP：讓外部 AI 用戶端經使用者核准讀寫工程。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/mcp_approval.py` | `twobyteasr/local_mcp/mcp_approval.py` |
| `twobyteasr/mcp_bridge.py` | `twobyteasr/local_mcp/mcp_bridge.py` |
| `twobyteasr/mcp_clients.py` | `twobyteasr/local_mcp/mcp_clients.py` |
| `twobyteasr/mcp_common.py` | `twobyteasr/local_mcp/mcp_common.py` |
| `twobyteasr/mcp_stdio.py` | `twobyteasr/local_mcp/mcp_stdio.py` |

## `twobyteasr/local_models/`

本機模型：模型清單與健康狀態、下載與儲存、模型工坊頁面、評測資料。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/download_diagnostics.py` | `twobyteasr/local_models/download_diagnostics.py` |
| `twobyteasr/macos_model_prepare.py` | `twobyteasr/local_models/macos_model_prepare.py` |
| `twobyteasr/model_associations.py` | `twobyteasr/local_models/model_associations.py` |
| `twobyteasr/model_benchmarks.py` | `twobyteasr/local_models/model_benchmarks.py` |
| `twobyteasr/model_download_cache.py` | `twobyteasr/local_models/model_download_cache.py` |
| `twobyteasr/model_download_diagnostic.py` | `twobyteasr/local_models/model_download_diagnostic.py` |
| `twobyteasr/model_evaluation_metadata.py` | `twobyteasr/local_models/model_evaluation_metadata.py` |
| `twobyteasr/model_registry.py` | `twobyteasr/local_models/model_registry.py` |
| `twobyteasr/model_removal.py` | `twobyteasr/local_models/model_removal.py` |
| `twobyteasr/model_root_settings.py` | `twobyteasr/local_models/model_root_settings.py` |
| `twobyteasr/model_runtime_cleanup.py` | `twobyteasr/local_models/model_runtime_cleanup.py` |
| `twobyteasr/model_storage.py` | `twobyteasr/local_models/model_storage.py` |
| `twobyteasr/model_task_metadata.py` | `twobyteasr/local_models/model_task_metadata.py` |
| `twobyteasr/model_workshop.py` | `twobyteasr/local_models/model_workshop.py` |

## `twobyteasr/media/`

媒體檔：匯入、探測、索引、相容副本、可用性檢查與彈幕檔。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/danmaku_binding.py` | `twobyteasr/media/danmaku_binding.py` |
| `twobyteasr/indexed_media.py` | `twobyteasr/media/indexed_media.py` |
| `twobyteasr/media_availability.py` | `twobyteasr/media/media_availability.py` |
| `twobyteasr/media_ingest.py` | `twobyteasr/media/media_ingest.py` |
| `twobyteasr/media_intake.py` | `twobyteasr/media/media_intake.py` |
| `twobyteasr/media_service.py` | `twobyteasr/media/media_service.py` |

## `twobyteasr/playback/`

工作台播放：mpv 程序、單一播放時鐘、音訊引擎、視訊解碼與多軌合成。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/audio_engine.py` | `twobyteasr/playback/audio_engine.py` |
| `twobyteasr/audio_envelope.py` | `twobyteasr/playback/audio_envelope.py` |
| `twobyteasr/audio_graph.py` | `twobyteasr/playback/audio_graph.py` |
| `twobyteasr/audio_playback_graph.py` | `twobyteasr/playback/audio_playback_graph.py` |
| `twobyteasr/audio_process.py` | `twobyteasr/playback/audio_process.py` |
| `twobyteasr/audio_session_status.py` | `twobyteasr/playback/audio_session_status.py` |
| `twobyteasr/avsync.py` | `twobyteasr/playback/avsync.py` |
| `twobyteasr/cue_audio_preview.py` | `twobyteasr/playback/cue_audio_preview.py` |
| `twobyteasr/owned_audio_tail.py` | `twobyteasr/playback/owned_audio_tail.py` |
| `twobyteasr/platform_audio.py` | `twobyteasr/playback/platform_audio.py` |
| `twobyteasr/platform_mpv.py` | `twobyteasr/playback/platform_mpv.py` |
| `twobyteasr/playback_clock.py` | `twobyteasr/playback/playback_clock.py` |
| `twobyteasr/playback_gc_budget.py` | `twobyteasr/playback/playback_gc_budget.py` |
| `twobyteasr/secondary_video.py` | `twobyteasr/playback/secondary_video.py` |
| `twobyteasr/secondary_video_legacy.py` | `twobyteasr/playback/secondary_video_legacy.py` |
| `twobyteasr/secondary_video_process.py` | `twobyteasr/playback/secondary_video_process.py` |
| `twobyteasr/studio_mpv.py` | `twobyteasr/playback/studio_mpv.py` |
| `twobyteasr/video_composition_worker.py` | `twobyteasr/playback/video_composition_worker.py` |
| `twobyteasr/video_compositor.py` | `twobyteasr/playback/video_compositor.py` |
| `twobyteasr/video_decode_pipe.py` | `twobyteasr/playback/video_decode_pipe.py` |
| `twobyteasr/video_decode_worker.py` | `twobyteasr/playback/video_decode_worker.py` |
| `twobyteasr/waveform_cache.py` | `twobyteasr/playback/waveform_cache.py` |

## `twobyteasr/projects/`

工程（.2byteproj）：資料模型、開啟／儲存／自動儲存／恢復、工程庫與最近工程。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/autosave_deadline.py` | `twobyteasr/projects/autosave_deadline.py` |
| `twobyteasr/media_graph_integrity.py` | `twobyteasr/projects/media_graph_integrity.py` |
| `twobyteasr/project_dirty_guard.py` | `twobyteasr/projects/project_dirty_guard.py` |
| `twobyteasr/project_display_name.py` | `twobyteasr/projects/project_display_name.py` |
| `twobyteasr/project_file_association.py` | `twobyteasr/projects/project_file_association.py` |
| `twobyteasr/project_range.py` | `twobyteasr/projects/project_range.py` |
| `twobyteasr/speaker_names.py` | `twobyteasr/projects/speaker_names.py` |
| `twobyteasr/speaker_organization.py` | `twobyteasr/projects/speaker_organization.py` |
| `twobyteasr/studio_project.py` | `twobyteasr/projects/studio_project.py` |
| `twobyteasr/studio_project_controller.py` | `twobyteasr/projects/studio_project_controller.py` |
| `twobyteasr/studio_revisions.py` | `twobyteasr/projects/studio_revisions.py` |
| `twobyteasr/studio_runtime_state.py` | `twobyteasr/projects/studio_runtime_state.py` |
| `twobyteasr/studio_session.py` | `twobyteasr/projects/studio_session.py` |

## `twobyteasr/providers/`

外部 AI 與雲端服務：文字 AI（LLM）、雲端語音辨識、CLI 供應商、端點與金鑰、請求與診斷。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/ai_providers.py` | `twobyteasr/providers/ai_providers.py` |
| `twobyteasr/api_endpoints.py` | `twobyteasr/providers/api_endpoints.py` |
| `twobyteasr/api_setup_catalog.py` | `twobyteasr/providers/api_setup_catalog.py` |
| `twobyteasr/api_setup_dialog.py` | `twobyteasr/providers/api_setup_dialog.py` |
| `twobyteasr/api_usage.py` | `twobyteasr/providers/api_usage.py` |
| `twobyteasr/asr_api_process.py` | `twobyteasr/providers/asr_api_process.py` |
| `twobyteasr/asr_http_transport.py` | `twobyteasr/providers/asr_http_transport.py` |
| `twobyteasr/asr_provider_snapshot.py` | `twobyteasr/providers/asr_provider_snapshot.py` |
| `twobyteasr/cli_schema.py` | `twobyteasr/providers/cli_schema.py` |
| `twobyteasr/cloud_api_test.py` | `twobyteasr/providers/cloud_api_test.py` |
| `twobyteasr/cloud_api_worker.py` | `twobyteasr/providers/cloud_api_worker.py` |
| `twobyteasr/cloud_asr_jobs.py` | `twobyteasr/providers/cloud_asr_jobs.py` |
| `twobyteasr/codex_cli_provider.py` | `twobyteasr/providers/codex_cli_provider.py` |
| `twobyteasr/dashscope_service.py` | `twobyteasr/providers/dashscope_service.py` |
| `twobyteasr/llm_adapter.py` | `twobyteasr/providers/llm_adapter.py` |
| `twobyteasr/llm_config.py` | `twobyteasr/providers/llm_config.py` |
| `twobyteasr/macos_keychain.py` | `twobyteasr/providers/macos_keychain.py` |
| `twobyteasr/model_discovery.py` | `twobyteasr/providers/model_discovery.py` |
| `twobyteasr/mosi_asr.py` | `twobyteasr/providers/mosi_asr.py` |
| `twobyteasr/network_policy.py` | `twobyteasr/providers/network_policy.py` |
| `twobyteasr/provider_diagnostics.py` | `twobyteasr/providers/provider_diagnostics.py` |
| `twobyteasr/provider_input_budget.py` | `twobyteasr/providers/provider_input_budget.py` |
| `twobyteasr/provider_registry.py` | `twobyteasr/providers/provider_registry.py` |
| `twobyteasr/provider_service.py` | `twobyteasr/providers/provider_service.py` |
| `twobyteasr/provider_stream.py` | `twobyteasr/providers/provider_stream.py` |
| `twobyteasr/public_api_response.py` | `twobyteasr/providers/public_api_response.py` |
| `twobyteasr/qwen31_asr.py` | `twobyteasr/providers/qwen31_asr.py` |
| `twobyteasr/request_operations.py` | `twobyteasr/providers/request_operations.py` |
| `twobyteasr/spark_asr.py` | `twobyteasr/providers/spark_asr.py` |
| `twobyteasr/structured_output.py` | `twobyteasr/providers/structured_output.py` |
| `twobyteasr/task_execution_events.py` | `twobyteasr/providers/task_execution_events.py` |
| `twobyteasr/temp_audio_storage.py` | `twobyteasr/providers/temp_audio_storage.py` |

## `twobyteasr/recognition/`

辨識任務：佇列入口、流程協調、辨識方案、結果與歷史、本機模型 worker 的呼叫、說話人。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/asr.py` | `twobyteasr/recognition/asr.py` |
| `twobyteasr/asr_progress.py` | `twobyteasr/recognition/asr_progress.py` |
| `twobyteasr/asr_schema.py` | `twobyteasr/recognition/asr_schema.py` |
| `twobyteasr/asr_source_evidence.py` | `twobyteasr/recognition/asr_source_evidence.py` |
| `twobyteasr/cache.py` | `twobyteasr/recognition/cache.py` |
| `twobyteasr/caption_arbitration.py` | `twobyteasr/recognition/caption_arbitration.py` |
| `twobyteasr/content_scene.py` | `twobyteasr/recognition/content_scene.py` |
| `twobyteasr/ctc_alignment.py` | `twobyteasr/recognition/ctc_alignment.py` |
| `twobyteasr/cue_boundary_refine.py` | `twobyteasr/recognition/cue_boundary_refine.py` |
| `twobyteasr/cue_evidence_slice.py` | `twobyteasr/recognition/cue_evidence_slice.py` |
| `twobyteasr/cue_forced_alignment.py` | `twobyteasr/recognition/cue_forced_alignment.py` |
| `twobyteasr/cue_word_alignment.py` | `twobyteasr/recognition/cue_word_alignment.py` |
| `twobyteasr/incremental_asr.py` | `twobyteasr/recognition/incremental_asr.py` |
| `twobyteasr/mlx_backend.py` | `twobyteasr/recognition/mlx_backend.py` |
| `twobyteasr/model_execution.py` | `twobyteasr/recognition/model_execution.py` |
| `twobyteasr/models.py` | `twobyteasr/recognition/transcript_data.py`（改名） |
| `twobyteasr/optional_model_details.py` | `twobyteasr/recognition/optional_model_details.py` |
| `twobyteasr/optional_model_process.py` | `twobyteasr/recognition/optional_model_process.py` |
| `twobyteasr/optional_models.py` | `twobyteasr/recognition/optional_models.py` |
| `twobyteasr/optional_timing.py` | `twobyteasr/recognition/optional_timing.py` |
| `twobyteasr/pipeline_runtime.py` | `twobyteasr/recognition/pipeline_runtime.py` |
| `twobyteasr/project_profiles.py` | `twobyteasr/recognition/recognition_profiles.py`（改名） |
| `twobyteasr/recognition_choices.py` | `twobyteasr/recognition/recognition_choices.py` |
| `twobyteasr/recognition_history.py` | `twobyteasr/recognition/recognition_history.py` |
| `twobyteasr/recognition_input.py` | `twobyteasr/recognition/recognition_input.py` |
| `twobyteasr/recognition_outcome.py` | `twobyteasr/recognition/recognition_outcome.py` |
| `twobyteasr/recognition_plan.py` | `twobyteasr/recognition/text_ai_plan.py`（改名） |
| `twobyteasr/recognition_plans.py` | `twobyteasr/recognition/recognition_plans.py` |
| `twobyteasr/recognition_recovery.py` | `twobyteasr/recognition/recognition_recovery.py` |
| `twobyteasr/recognition_result.py` | `twobyteasr/recognition/recognition_result.py` |
| `twobyteasr/reporting.py` | `twobyteasr/recognition/reporting.py` |
| `twobyteasr/runtime.py` | `twobyteasr/recognition/run_context.py`（改名） |
| `twobyteasr/script_match.py` | `twobyteasr/recognition/script_match.py` |
| `twobyteasr/service.py` | `twobyteasr/recognition/service.py` |
| `twobyteasr/speaker_diarization.py` | `twobyteasr/recognition/speaker_diarization.py` |
| `twobyteasr/speaker_evidence.py` | `twobyteasr/recognition/speaker_evidence.py` |
| `twobyteasr/speaker_identity.py` | `twobyteasr/recognition/speaker_identity.py` |
| `twobyteasr/speaker_recovery.py` | `twobyteasr/recognition/speaker_recovery.py` |
| `twobyteasr/speaker_roles.py` | `twobyteasr/recognition/speaker_roles.py` |
| `twobyteasr/speaker_strategy.py` | `twobyteasr/recognition/speaker_strategy.py` |
| `twobyteasr/speakers.py` | `twobyteasr/recognition/speakers.py` |
| `twobyteasr/startup_selftest.py` | `twobyteasr/recognition/startup_selftest.py` |
| `twobyteasr/structured_failure.py` | `twobyteasr/recognition/structured_failure.py` |
| `twobyteasr/transcript_evidence.py` | `twobyteasr/recognition/transcript_evidence.py` |
| `twobyteasr/word_timing_provenance.py` | `twobyteasr/recognition/word_timing_provenance.py` |

## `twobyteasr/rendering/`

字幕畫面渲染：LIVE 預覽、Remotion 渲染服務、ASS 編譯、像素快取與 mpv 疊加層。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/advanced_live_renderer.py` | `twobyteasr/rendering/advanced_live_renderer.py` |
| `twobyteasr/advanced_preview.py` | `twobyteasr/rendering/advanced_preview.py` |
| `twobyteasr/advanced_renderer.py` | `twobyteasr/rendering/advanced_renderer.py` |
| `twobyteasr/ass_compile_actor.py` | `twobyteasr/rendering/ass_compile_actor.py` |
| `twobyteasr/ass_compiler.py` | `twobyteasr/rendering/ass_compiler.py` |
| `twobyteasr/ass_font_units.py` | `twobyteasr/rendering/ass_font_units.py` |
| `twobyteasr/caption_boundary_publisher.py` | `twobyteasr/rendering/caption_boundary_publisher.py` |
| `twobyteasr/caption_pixel_cache.py` | `twobyteasr/rendering/caption_pixel_cache.py` |
| `twobyteasr/caption_playback_cache.py` | `twobyteasr/rendering/caption_playback_cache.py` |
| `twobyteasr/caption_proxy.py` | `twobyteasr/rendering/caption_proxy.py` |
| `twobyteasr/caption_scene.py` | `twobyteasr/rendering/caption_scene.py` |
| `twobyteasr/latest_work.py` | `twobyteasr/rendering/latest_work.py` |
| `twobyteasr/live_layer_cache.py` | `twobyteasr/rendering/live_layer_cache.py` |
| `twobyteasr/live_web_preview.py` | `twobyteasr/rendering/live_web_preview.py` |
| `twobyteasr/overlay_buffer.py` | `twobyteasr/rendering/overlay_buffer.py` |
| `twobyteasr/overlay_session.py` | `twobyteasr/rendering/overlay_session.py` |
| `twobyteasr/platform_browser.py` | `twobyteasr/rendering/platform_browser.py` |
| `twobyteasr/renderer_service.py` | `twobyteasr/rendering/renderer_service.py` |
| `twobyteasr/studio_live_canvas.py` | `twobyteasr/rendering/studio_live_canvas.py` |
| `twobyteasr/subtitle_raster_publisher.py` | `twobyteasr/rendering/subtitle_raster_publisher.py` |
| `twobyteasr/visual_runtime.py` | `twobyteasr/rendering/visual_runtime.py` |
| `twobyteasr/web_caption_preflight.py` | `twobyteasr/rendering/web_caption_preflight.py` |

## `twobyteasr/storage/`

使用者資料：設定檔、快取清點與清理、舊資料辨識、媒體保存。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/runtime_cache.py` | `twobyteasr/storage/runtime_cache.py` |
| `twobyteasr/settings.py` | `twobyteasr/storage/settings.py` |
| `twobyteasr/storage_legacy.py` | `twobyteasr/storage/storage_legacy.py` |
| `twobyteasr/storage_media_assets.py` | `twobyteasr/storage/storage_media_assets.py` |
| `twobyteasr/storage_media_preservation.py` | `twobyteasr/storage/storage_media_preservation.py` |
| `twobyteasr/storage_service.py` | `twobyteasr/storage/storage_service.py` |
| `twobyteasr/storage_ui.py` | `twobyteasr/storage/storage_ui.py` |
| `twobyteasr/theme_persistence.py` | `twobyteasr/storage/atomic_files.py`（改名） |

## `twobyteasr/studio/`

工作台畫面：SubtitleStudioPage 與其分工混入、時間軸元件、影片畫布、面板與快捷鍵。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/display_handoff_ui.py` | `twobyteasr/studio/display_handoff_ui.py` |
| `twobyteasr/gui_thread_handoff.py` | `twobyteasr/studio/gui_thread_handoff.py` |
| `twobyteasr/interaction_runtime.py` | `twobyteasr/studio/interaction_runtime.py` |
| `twobyteasr/project_range_ui.py` | `twobyteasr/studio/project_range_ui.py` |
| `twobyteasr/selection_geometry.py` | `twobyteasr/studio/selection_geometry.py` |
| `twobyteasr/shortcut_registry.py` | `twobyteasr/studio/shortcut_registry.py` |
| `twobyteasr/studio_advanced_flow.py` | `twobyteasr/studio/studio_advanced_flow.py` |
| `twobyteasr/studio_ai_flow.py` | `twobyteasr/studio/studio_ai_flow.py` |
| `twobyteasr/studio_ai_progress_window.py` | `twobyteasr/studio/studio_ai_progress_window.py` |
| `twobyteasr/studio_analysis_request.py` | `twobyteasr/studio/studio_analysis_request.py` |
| `twobyteasr/studio_ass_flow.py` | `twobyteasr/studio/studio_ass_flow.py` |
| `twobyteasr/studio_autocut.py` | `twobyteasr/studio/studio_autocut.py` |
| `twobyteasr/studio_bilingual.py` | `twobyteasr/studio/studio_bilingual.py` |
| `twobyteasr/studio_canvas_edit.py` | `twobyteasr/studio/studio_canvas_edit.py` |
| `twobyteasr/studio_cards.py` | `twobyteasr/studio/studio_cards.py` |
| `twobyteasr/studio_context_tabs.py` | `twobyteasr/studio/studio_context_tabs.py` |
| `twobyteasr/studio_ctc_refine.py` | `twobyteasr/studio/studio_ctc_refine.py` |
| `twobyteasr/studio_cue_controller.py` | `twobyteasr/studio/studio_cue_controller.py` |
| `twobyteasr/studio_cue_table.py` | `twobyteasr/studio/studio_cue_table.py` |
| `twobyteasr/studio_cut_refine.py` | `twobyteasr/studio/studio_cut_refine.py` |
| `twobyteasr/studio_danmaku.py` | `twobyteasr/studio/studio_danmaku.py` |
| `twobyteasr/studio_edit_assembly.py` | `twobyteasr/studio/studio_edit_assembly.py` |
| `twobyteasr/studio_find_replace.py` | `twobyteasr/studio/studio_find_replace.py` |
| `twobyteasr/studio_geometry.py` | `twobyteasr/studio/studio_geometry.py` |
| `twobyteasr/studio_helpers.py` | `twobyteasr/studio/studio_helpers.py` |
| `twobyteasr/studio_highlight_analyzer.py` | `twobyteasr/studio/studio_highlight_analyzer.py` |
| `twobyteasr/studio_highlight_ui.py` | `twobyteasr/studio/studio_highlight_ui.py` |
| `twobyteasr/studio_hub.py` | `twobyteasr/studio/studio_hub.py` |
| `twobyteasr/studio_media_availability.py` | `twobyteasr/studio/studio_media_availability.py` |
| `twobyteasr/studio_media_drop.py` | `twobyteasr/studio/studio_media_drop.py` |
| `twobyteasr/studio_media_flow.py` | `twobyteasr/studio/studio_media_flow.py` |
| `twobyteasr/studio_media_pool_ui.py` | `twobyteasr/studio/studio_media_pool_ui.py` |
| `twobyteasr/studio_performance.py` | `twobyteasr/studio/studio_performance.py` |
| `twobyteasr/studio_playback_flow.py` | `twobyteasr/studio/studio_playback_flow.py` |
| `twobyteasr/studio_position_overlay.py` | `twobyteasr/studio/studio_position_overlay.py` |
| `twobyteasr/studio_project_flow.py` | `twobyteasr/studio/studio_project_flow.py` |
| `twobyteasr/studio_punctuation.py` | `twobyteasr/studio/studio_punctuation.py` |
| `twobyteasr/studio_qt_preview.py` | `twobyteasr/studio/studio_qt_preview.py` |
| `twobyteasr/studio_readiness.py` | `twobyteasr/studio/studio_readiness.py` |
| `twobyteasr/studio_realign.py` | `twobyteasr/studio/studio_realign.py` |
| `twobyteasr/studio_reasr.py` | `twobyteasr/studio/studio_reasr.py` |
| `twobyteasr/studio_review_ui.py` | `twobyteasr/studio/studio_review_ui.py` |
| `twobyteasr/studio_script_match.py` | `twobyteasr/studio/studio_script_match.py` |
| `twobyteasr/studio_sentence_refine_ui.py` | `twobyteasr/studio/studio_sentence_refine_ui.py` |
| `twobyteasr/studio_shortcuts.py` | `twobyteasr/studio/studio_shortcuts.py` |
| `twobyteasr/studio_speaker_manager.py` | `twobyteasr/studio/studio_speaker_manager.py` |
| `twobyteasr/studio_speaker_roles.py` | `twobyteasr/studio/studio_speaker_roles.py` |
| `twobyteasr/studio_speech_cut.py` | `twobyteasr/studio/studio_speech_cut.py` |
| `twobyteasr/studio_text_tools.py` | `twobyteasr/studio/studio_text_tools.py` |
| `twobyteasr/studio_timeline.py` | `twobyteasr/studio/studio_timeline.py` |
| `twobyteasr/studio_timing_preview.py` | `twobyteasr/studio/studio_timing_preview.py` |
| `twobyteasr/studio_toolbar_layout.py` | `twobyteasr/studio/studio_toolbar_layout.py` |
| `twobyteasr/studio_track_header.py` | `twobyteasr/studio/studio_track_header.py` |
| `twobyteasr/studio_transition_ui.py` | `twobyteasr/studio/studio_transition_ui.py` |
| `twobyteasr/studio_translation_dialog.py` | `twobyteasr/studio/studio_translation_dialog.py` |
| `twobyteasr/studio_ui.py` | `twobyteasr/studio/studio_ui.py` |
| `twobyteasr/studio_video_canvas.py` | `twobyteasr/studio/studio_video_canvas.py` |
| `twobyteasr/studio_video_flow.py` | `twobyteasr/studio/studio_video_flow.py` |
| `twobyteasr/studio_video_track.py` | `twobyteasr/studio/studio_video_track.py` |
| `twobyteasr/studio_widgets.py` | `twobyteasr/studio/studio_widgets.py` |
| `twobyteasr/studio_workspace.py` | `twobyteasr/studio/studio_workspace.py` |
| `twobyteasr/subtitle_layout_ui.py` | `twobyteasr/studio/subtitle_layout_ui.py` |
| `twobyteasr/timeline_merge.py` | `twobyteasr/studio/timeline_merge.py` |
| `twobyteasr/timeline_razor.py` | `twobyteasr/studio/timeline_razor.py` |
| `twobyteasr/timeline_scrub.py` | `twobyteasr/studio/timeline_scrub.py` |
| `twobyteasr/transport_cursor_overlay.py` | `twobyteasr/studio/transport_cursor_overlay.py` |
| `twobyteasr/video_filmstrip.py` | `twobyteasr/studio/video_filmstrip.py` |

## `twobyteasr/subtitle_rules/`

辨識後整理字幕條的規則：斷句、校對、標點、數字、清理、翻譯與字幕時長。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/correction.py` | `twobyteasr/subtitle_rules/correction.py` |
| `twobyteasr/correction_safety.py` | `twobyteasr/subtitle_rules/correction_safety.py` |
| `twobyteasr/cue_cleanup.py` | `twobyteasr/subtitle_rules/cue_cleanup.py` |
| `twobyteasr/display_timing.py` | `twobyteasr/subtitle_rules/display_timing.py` |
| `twobyteasr/english_segmentation.py` | `twobyteasr/subtitle_rules/english_segmentation.py` |
| `twobyteasr/english_text.py` | `twobyteasr/subtitle_rules/english_text.py` |
| `twobyteasr/grouping.py` | `twobyteasr/subtitle_rules/grouping.py` |
| `twobyteasr/grouping_request.py` | `twobyteasr/subtitle_rules/grouping_request.py` |
| `twobyteasr/intra_phrase_spacing.py` | `twobyteasr/subtitle_rules/intra_phrase_spacing.py` |
| `twobyteasr/japanese_morphology.py` | `twobyteasr/subtitle_rules/japanese_morphology.py` |
| `twobyteasr/language_rules.py` | `twobyteasr/subtitle_rules/language_rules.py` |
| `twobyteasr/number_fidelity.py` | `twobyteasr/subtitle_rules/number_fidelity.py` |
| `twobyteasr/output.py` | `twobyteasr/subtitle_rules/output.py` |
| `twobyteasr/polishing.py` | `twobyteasr/subtitle_rules/polishing.py` |
| `twobyteasr/punctuation_style.py` | `twobyteasr/subtitle_rules/punctuation_style.py` |
| `twobyteasr/recognition_translation.py` | `twobyteasr/subtitle_rules/recognition_translation.py` |
| `twobyteasr/segmentation.py` | `twobyteasr/subtitle_rules/segmentation.py` |
| `twobyteasr/segmentation_alignment.py` | `twobyteasr/subtitle_rules/segmentation_alignment.py` |
| `twobyteasr/sentence_refine.py` | `twobyteasr/subtitle_rules/sentence_refine.py` |
| `twobyteasr/studio_qc.py` | `twobyteasr/subtitle_rules/studio_qc.py` |
| `twobyteasr/studio_review.py` | `twobyteasr/subtitle_rules/studio_review.py` |
| `twobyteasr/stutter_cleanup.py` | `twobyteasr/subtitle_rules/stutter_cleanup.py` |
| `twobyteasr/subtitle_fidelity.py` | `twobyteasr/subtitle_rules/subtitle_fidelity.py` |
| `twobyteasr/subtitle_translation.py` | `twobyteasr/subtitle_rules/subtitle_translation.py` |
| `twobyteasr/text_rules.py` | `twobyteasr/subtitle_rules/text_rules.py` |
| `twobyteasr/text_similarity.py` | `twobyteasr/subtitle_rules/text_similarity.py` |
| `twobyteasr/timing.py` | `twobyteasr/subtitle_rules/timing.py` |

## `twobyteasr/system/`

這台電腦的執行環境：Python 執行環境登記與檢查、子程序啟動與結束、硬體、作業系統差異。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/environment.py` | `twobyteasr/system/environment.py` |
| `twobyteasr/hardware.py` | `twobyteasr/system/hardware.py` |
| `twobyteasr/platform_macos.py` | `twobyteasr/system/platform_macos.py` |
| `twobyteasr/platform_media.py` | `twobyteasr/system/platform_media.py` |
| `twobyteasr/process_job.py` | `twobyteasr/system/process_job.py` |
| `twobyteasr/processes.py` | `twobyteasr/system/processes.py` |
| `twobyteasr/resource_governor.py` | `twobyteasr/system/resource_governor.py` |
| `twobyteasr/runtime_download_cache.py` | `twobyteasr/system/runtime_download_cache.py` |
| `twobyteasr/runtime_registry.py` | `twobyteasr/system/runtime_registry.py` |
| `twobyteasr/windows_ipc.py` | `twobyteasr/system/windows_ipc.py` |

## `twobyteasr/timeline/`

時間軸的資料與規則：工程時間與媒體時間換算、剪輯序列、編輯指令（含撤銷）、選取與吸附。

| 舊位置 | 新位置 |
| --- | --- |
| `twobyteasr/caption_frame_time.py` | `twobyteasr/timeline/caption_frame_time.py` |
| `twobyteasr/caption_source_receipts.py` | `twobyteasr/timeline/caption_source_receipts.py` |
| `twobyteasr/clip_time_mapper.py` | `twobyteasr/timeline/clip_time_mapper.py` |
| `twobyteasr/media_time.py` | `twobyteasr/timeline/media_time.py` |
| `twobyteasr/selection_scope.py` | `twobyteasr/timeline/selection_scope.py` |
| `twobyteasr/studio_caption_timeline.py` | `twobyteasr/timeline/studio_caption_timeline.py` |
| `twobyteasr/studio_clip_edit.py` | `twobyteasr/timeline/studio_clip_edit.py` |
| `twobyteasr/studio_commands.py` | `twobyteasr/timeline/studio_commands.py` |
| `twobyteasr/studio_design_target.py` | `twobyteasr/timeline/studio_design_target.py` |
| `twobyteasr/studio_edit_commands.py` | `twobyteasr/timeline/studio_edit_commands.py` |
| `twobyteasr/studio_edit_sequence.py` | `twobyteasr/timeline/studio_edit_sequence.py` |
| `twobyteasr/studio_group_snap.py` | `twobyteasr/timeline/studio_group_snap.py` |
| `twobyteasr/studio_media_commands.py` | `twobyteasr/timeline/studio_media_commands.py` |
| `twobyteasr/studio_media_pool.py` | `twobyteasr/timeline/studio_media_pool.py` |
| `twobyteasr/studio_selection.py` | `twobyteasr/timeline/studio_selection.py` |
| `twobyteasr/studio_sequence_mapper.py` | `twobyteasr/timeline/studio_sequence_mapper.py` |
| `twobyteasr/studio_timing.py` | `twobyteasr/timeline/studio_timing.py` |
| `twobyteasr/studio_track_delete.py` | `twobyteasr/timeline/studio_track_delete.py` |
| `twobyteasr/studio_track_gain.py` | `twobyteasr/timeline/studio_track_gain.py` |
| `twobyteasr/studio_transitions.py` | `twobyteasr/timeline/studio_transitions.py` |
| `twobyteasr/timeline_cue_gesture.py` | `twobyteasr/timeline/timeline_cue_gesture.py` |
