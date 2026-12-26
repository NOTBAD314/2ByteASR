# 被測核心的行覆蓋率

在套用全部補丁的樹上量測：種子 9001，9 種情境，tiny／small／dense，約 6,000 次有效變更。只計算載入的模組；沒有列出的是遮罩、3D、轉場、播放等不在本輪範圍的模組。

| 模組 | 行數 | 覆蓋 |
|---|--:|--:|
| `timeline/managed_caption_split.py` | 107 | 100% |
| `timeline/studio_ripple_target.py` | 74 | 97% |
| `timeline/media_clipboard.py` | 125 | 90% |
| `timeline/studio_selection.py` | 231 | 89% |
| `timeline/razor_splice.py` | 124 | 86% |
| `timeline/caption_translation_splice.py` | 120 | 84% |
| `timeline/studio_clip_edit.py` | 890 | 78% |
| `timeline/studio_media_commands.py` | 294 | 77% |
| `studio/history_drawer_ui.py` | 439 | 77% |
| `timeline/audio_keyframes.py` | 104 | 76% |
| `timeline/caption_translation_revision.py` | 114 | 75% |
| `timeline/cue_delta.py` | 130 | 72% |
| `timeline/caption_interval_tree.py` | 509 | 71% |
| `timeline/caption_revision.py` | 518 | 68% |
| `projects/edit_journal.py` | 236 | 65% |
| `timeline/studio_caption_timeline.py` | 548 | 57% |
| `timeline/studio_commands.py` | 1412 | 48% |
| `projects/studio_project.py` | 2502 | 48% |
| `timeline/caption_frame_time.py` | 40 | 48% |
| `subtitle_rules/subtitle_translation.py` | 1845 | 40% |
| `timeline/studio_edit_sequence.py` | 844 | 40% |
| `timeline/studio_media_pool.py` | 663 | 35% |
| `timeline/managed_caption_splice.py` | 157 | 29% |
| `timeline/managed_caption_fields.py` | 144 | 26% |
| `timeline/caption_source_receipts.py` | 65 | 25% |
| `projects/studio_save.py` | 404 | 10% |
| `timeline/caption_copy_command.py` | 217 | 10% |

全部載入的模組（含不在範圍內的）：45%。
