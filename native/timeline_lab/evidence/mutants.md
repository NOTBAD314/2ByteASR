# 故意放入的 56 種錯誤

| injected defect | rule it breaks | noticed after | as | without the model |
|---|---|---|---|---|
| `ripple_start_off_by_one` | Q removes exactly the time up to the playhead | 2 changes, sequence 1 | `state/ripple_start/audio_tracks[].clips[].timeline_out_ms` | `invariant/ripple_start/ripple_takes_one_stretch_out: audio_tracks[]` |
| `ripple_end_off_by_one` | W removes exactly the time from the playhead | 6 changes, sequence 1 | `state/ripple_end/audio_tracks[].clips[].timeline_out_ms` | `invariant/ripple_end/ripple_takes_one_stretch_out: audio_tracks[]` |
| `ranges_removed_front_to_back` | several ranges are removed as one edit | 67 changes, sequence 1 | `state/ripple_ranges/video_tracks[].clips` | `invariant/ripple_ranges/ripple_takes_one_stretch_out: video_tracks[]` |
| `ripple_moves_locked_captions` | a locked lane never changes | 8 changes, sequence 1 | `state/ripple_end/cues[].end_ms` | `invariant/ripple_end/locked_captions: cues[]` |
| `ripple_leaves_captions_behind` | captions follow a ripple | 2 changes, sequence 1 | `state/ripple_start/cues[].end_ms` | `invariant/ripple_start/ripple_takes_one_stretch_out: cues[]` |
| `ripple_moves_lanes_that_do_not_follow` | a lane switched off does not follow | 301 changes, sequence 4 | `state/ripple_start/cues[].start_ms` | `invariant/ripple_start/ripple_off_captions: cues[]` |
| `ripple_moves_volume_keys` | volume keys stay on the project clock | 2 changes, sequence 1 | `state/ripple_start/audio_tracks[].gain_keys` | `invariant/clipboard_paste/volume_keys_stay: audio_tracks[].gain_keys` |
| `split_repeats_the_source` | the halves of a split continue each other in the source | 11 changes, sequence 1 | `invariant/split_clip/linked_audio_matches_picture: audio_tracks[].clips[]` | `invariant/split_clip/linked_audio_matches_picture: audio_tracks[].clips[]` |
| `split_of_a_fast_clip_ignores_the_rate` | source time follows the rate | 11 changes, sequence 1 | `state/split_clip/video_tracks[].clips[].source_in_ms` | `invariant/split_clip/rate_matches_span: video_tracks[].clips[]` |
| `split_loses_keyframes` | keyframes survive a split | 119 changes, sequence 2 | `state/split_at/video_tracks[].clips[].keys` | `state/undo/history: video_tracks[].clips[].keys[]` |
| `trim_reads_past_the_file` | source times stay inside the file | 0 changes, sequence 1 | `state/trim_clip/video_tracks[].clips[].source_out_ms` | `invariant/trim_clip/source_inside_file: video_tracks[].clips[].source` |
| `move_leaves_linked_sound` | linked sound moves with its picture | 13 changes, sequence 1 | `state/move_selection/audio_tracks[].clips[].timeline_in_ms` | `invariant/ripple_ranges/ripple_takes_one_stretch_out: audio_tracks[]` |
| `move_forgets_word_times` | word times move with their caption | 101 changes, sequence 2 | `state/shift_cues/cues[].words` | `invariant/add_cue/other_captions_stay: cues[]` |
| `delete_leaves_linked_sound` | linked sound goes with its picture | 59 changes, sequence 1 | `state/delete_selection/audio_tracks[].clips.len` | `invariant/delete_selection/linked_audio_has_owner: audio_tracks[].clips[].linked_video_clip_id` |
| `copy_keeps_the_identity` | identities are unique | 47 changes, sequence 1 | `state/copy_selection/cues[].start_ms` | `invariant/copy_selection/unique_ids: clips and cues` |
| `rate_cuts_the_last_millisecond` | timeline length is the rounded source length over the rate | 1 changes, sequence 1 | `state/set_rate/video_tracks[].clips[].timeline_out_ms` | `invariant/set_rate/linked_audio_matches_picture: audio_tracks[].clips[]` |
| `relink_keeps_the_old_length` | no clip goes past a shorter file | 1324 changes, sequence 14 | `state/relink_asset/video_tracks[].clips[].timeline_out_ms` | `invariant/relink_asset/source_inside_file: video_tracks[].clips[].source` |
| `split_caption_loses_words` | word times survive a division between words | 300 changes, sequence 4 | `state/split_cue/cues[].words` | `invariant/ripple_start/ripple_off_captions: cues[]` |
| `split_caption_keeps_old_offsets` | words name the characters they stand for | 300 changes, sequence 4 | `state/split_cue/cues[].words` | `invariant/split_cue/word_text: cues[].words[]` |
| `join_puts_the_later_text_first` | joined text follows time | 124 changes, sequence 2 | `state/merge_cues/cues[].text` | `invariant/merge_cues/division_keeps_all_text: cues[].text` |
| `edited_word_shifts_no_offsets` | later words move with the length of an edited one | 202 changes, sequence 3 | `state/edit_word/cues[].words` | `invariant/edit_word/word_text: cues[].words[]` |
| `edit_is_not_marked_as_a_persons` | a person's text is protected | 202 changes, sequence 3 | `state/edit_word/cues[].manual_text` | `state/checkout/history: cues[].manual_text` |
| `undo_forgets_keyframes` | undo restores everything | 188 changes, sequence 2 | `state/undo/video_tracks[].clips[].keys` | `state/undo/history: video_tracks[].clips[].keys[]` |
| `undo_forgets_translations` | undo restores everything | 142 changes, sequence 2 | `state/undo/cues[].translation` | `state/undo/history: cues[].translation` |
| `undo_changes_the_lane_locks` | caption locks are not part of undo | 327 changes, sequence 4 | `state/undo/project.locked_speakers` | `refused_but_changed/move_clips/locked_speakers[]` |
| `redo_leaves_captions` | redo restores the committed state | 146 changes, sequence 2 | `state/redo/cues` | `state/redo/history: cues[]` |
| `branch_carries_volume_keys_over` | a new branch does not reach into an old one | 179 changes, sequence 2 | `state/checkout/audio_tracks[].gain_keys` | `state/checkout/history: audio_tracks[].gain_keys[].centi_db` |
| `crash_on_undo_of_a_join` | the core keeps answering | 5 changes, sequence 1 | `fault/undo/core` | `fault/undo/core` |
| `reopen_drops_the_last_volume_key` | a reopened project is the saved one | 76 changes, sequence 1 | `state/reopen/audio_tracks[].gain_keys[]` | `state/reopen/audio_tracks[].gain_keys[]` |
| `reopen_rounds_word_times` | a reopened project is the saved one | 520 changes, sequence 6 | `state/reopen/cues[].words[].start_ms` | `state/reopen/cues[].words[].start_ms` |
| `reopen_unlocks_lanes` | a reopened project is the saved one | 580 changes, sequence 6 | `state/reopen/locked_speakers[]` | `state/reopen/locked_speakers[]` |
| `copy_shares_data` | copies of a project are independent | 100 changes, sequence 1 | `copy_changed/check_copy/audio_tracks[].clips[].id` | `copy_changed/check_copy/audio_tracks[].clips[].id` |
| `repeated_request_applied_again` | a repeated request has no second effect | 28 changes, sequence 1 | `answer/resend/outcome` | `answer/resend/outcome` |
| `stale_revision_accepted` | an outdated edit is refused | 29 changes, sequence 1 | `answer/future_revision/outcome` | `answer/future_revision/outcome` |
| `other_projects_command_accepted` | nothing is written across projects | 19 changes, sequence 1 | `answer/wrong_project/outcome` | `answer/wrong_project/outcome` |
| `refusal_changes_the_project` | a refused edit changes nothing | 10 changes, sequence 1 | `refused_but_changed/shift_cues/cues[].end_ms` | `refused_but_changed/shift_cues/cues[].end_ms` |
| `late_translation_replaces_a_persons` | what a person typed wins over a machine result | 262 changes, sequence 3 | `state/deliver_job/cues[].translation` | `invariant/deliver_job/result_writes_only_what_was_asked: cues[].translation` |
| `late_translation_ignores_changed_text` | a result is written only where its input is unchanged | 142 changes, sequence 2 | `refused_but_changed/deliver_job/cues[].translation` | `refused_but_changed/deliver_job/cues[].translation` |
| `locked_picture_lane_drifts` | a locked lane never changes | 49 changes, sequence 1 | `state/ripple_end/video_tracks[].clips[].timeline_in_ms` | `invariant/ripple_end/linked_audio_matches_picture: audio_tracks[].clips[]` |
| `time_drifts_slowly` | no accumulated rounding | 159 changes, sequence 2 | `state/ripple_start/cues[].end_ms` | `invariant/ripple_start/ripple_takes_one_stretch_out: cues[]` |
| `undo_shifts_the_source_of_fast_clips` | undo restores everything, to the millisecond | 4 changes, sequence 1 | `state/undo/video_tracks[].clips[].source_in_ms` | `state/undo/history: video_tracks[].clips[].source_in_ms` |
| `divided_translation_is_dropped` | a division keeps the translation | 267 changes, sequence 3 | `invariant/split_cue/division_keeps_all_text: cues[].translation` | `invariant/split_cue/division_keeps_all_text: cues[].translation` |
| `redo_translates_differently` | redo restores the committed state | 146 changes, sequence 2 | `state/redo/cues[].translation` | `state/redo/history: cues[].translation` |
| `revision_is_always_nought` | an outdated edit can be told from a new one | 0 changes, sequence 1 | `answer/trim_clip/revision` | `answer/trim_clip/revision` |
| `revision_counts_refusals` | a refusal changes nothing | 10 changes, sequence 1 | `answer/shift_cues/revision` | `answer/shift_cues/revision` |
| `answer_names_another_revision` | an answer names the revision it made | 0 changes, sequence 1 | `answer/trim_clip/revision` | `answer/trim_clip/revision` |
| `every_refusal_is_a_missing_object` | a refusal says why | 10 changes, sequence 1 | `answer/shift_cues/reason` | `answer/shift_cues/reason` |
| `ripple_empties_the_project` | Q/W leave every other clip | 6 changes, sequence 1 | `state/ripple_end/video_tracks[].clips` | `invariant/ripple_end/ripple_takes_one_stretch_out: video_tracks[]` |
| `split_halves_change_places` | the halves of a split continue each other in the source | 11 changes, sequence 1 | `state/split_clip/video_tracks[].clips[].source_in_ms` | `invariant/split_clip/rate_matches_span: video_tracks[].clips[]` |
| `unlocking_loses_a_clip` | a lock changes only the lock | 352 changes, sequence 4 | `state/set_track_lock/video_tracks[].clips` | `invariant/set_track_lock/linked_audio_has_owner: audio_tracks[].clips[].linked_video_clip_id` |
| `translation_deletes_a_clip` | a background result writes only its captions | 262 changes, sequence 3 | `state/deliver_job/video_tracks[].clips` | `invariant/deliver_job/result_writes_only_what_was_asked: video_tracks[].clips[]` |
| `translation_is_written_everywhere` | a background result writes only its captions | 262 changes, sequence 3 | `state/deliver_job/cues[].translation` | `invariant/deliver_job/result_writes_only_what_was_asked: cues[].translation` |
| `edited_word_takes_a_neighbour_along` | an edit of one caption leaves the others | 537 changes, sequence 6 | `state/edit_word/cues` | `invariant/edit_word/other_captions_stay: cues[]` |
| `trim_moves_the_next_clip` | an edit of one clip leaves the others | 25 changes, sequence 1 | `state/trim_clip/video_tracks[].clips[].timeline_in_ms` | `invariant/trim_clip/linked_audio_matches_picture: audio_tracks[].clips[]` |
| `caption_takes_the_name_of_a_clip` | identities are unique across kinds | 38 changes, sequence 1 | `invariant/add_cue/unique_ids: clips and cues` | `invariant/add_cue/unique_ids: clips and cues` |
| `far_pull_rounds_every_time` | no accumulated rounding | 45 changes, sequence 1 | `state/add_cue/video_tracks[].clips[].source` | `invariant/add_cue/other_clips_stay: video_tracks[].clips[]` |

56 of 56 noticed, 56 of them also by the rules that need no model
