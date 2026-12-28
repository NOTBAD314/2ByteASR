# 第一層：每條命令的邊界測試

## 套用全部補丁後

| command | inputs | accepted | refused | left open | failed | reasons for refusing |
|---|--:|--:|--:|--:|--:|---|
| add_cue | 192 | 50 | 142 | 0 | 0 | Locked 10, Range 132 |
| checkout | 2 | 0 | 2 | 0 | 0 | Nothing 2 |
| clipboard_copy | 42 | 24 | 18 | 0 | 0 | Locked 10, Nothing 8 |
| clipboard_paste | 338 | 125 | 213 | 0 | 0 | Collision 95, Nothing 118 |
| copy_selection | 504 | 192 | 312 | 0 | 0 | Collision 228, Locked 84 |
| delete_cues | 38 | 32 | 6 | 0 | 0 | Locked 2, NotFound 2, Nothing 2 |
| delete_gain_key | 120 | 4 | 116 | 0 | 0 | Locked 24, NotFound 92 |
| delete_selection | 42 | 35 | 7 | 0 | 0 | Locked 7 |
| delete_video_key | 174 | 6 | 168 | 0 | 0 | Locked 16, NotFound 152 |
| deliver_job | 242 | 33 | 209 | 0 | 0 | NotFound 2, Stale 207 |
| detach_audio | 12 | 9 | 3 | 0 | 0 | Locked 1, NotFound 2 |
| edit_word | 192 | 66 | 126 | 0 | 0 | Locked 15, NotFound 67, Range 44 |
| merge_cues | 24 | 15 | 9 | 0 | 0 | Invalid 6, Locked 1, NotFound 2 |
| move_clips | 246 | 125 | 110 | 11 | 0 | Collision 78, Locked 21, Range 11 |
| move_selection | 504 | 211 | 152 | 141 | 0 | Collision 68, Locked 84 |
| move_to_track | 246 | 64 | 169 | 13 | 0 | Collision 37, Locked 45, NotFound 59, Range 28 |
| redo | 8 | 2 | 6 | 0 | 0 | Nothing 6 |
| relink_asset | 50 | 28 | 16 | 6 | 0 | Locked 2, NotFound 2, Range 12 |
| ripple_end | 366 | 269 | 85 | 12 | 0 | Boundary 79, Locked 3, Range 3 |
| ripple_ranges | 84 | 54 | 14 | 16 | 0 | Range 14 |
| ripple_start | 366 | 269 | 85 | 12 | 0 | Boundary 85 |
| set_caption_ripple | 16 | 8 | 0 | 8 | 0 |  |
| set_cue_interval | 504 | 217 | 274 | 13 | 0 | Locked 90, Range 184 |
| set_gain_key | 600 | 252 | 348 | 0 | 0 | Collision 20, Locked 120, Range 208 |
| set_rate | 156 | 74 | 71 | 11 | 0 | Collision 14, Locked 13, Range 44 |
| set_speaker_lock | 16 | 9 | 0 | 7 | 0 |  |
| set_track_lock | 40 | 16 | 8 | 16 | 0 | NotFound 8 |
| set_translation | 100 | 71 | 27 | 2 | 0 | Locked 7, NotFound 2, Nothing 18 |
| set_video_key | 696 | 544 | 152 | 0 | 0 | Locked 64, Range 88 |
| shift_cues | 240 | 203 | 24 | 13 | 0 | Locked 18, NotFound 6 |
| split_at | 204 | 158 | 42 | 4 | 0 | Boundary 42 |
| split_audio | 162 | 35 | 127 | 0 | 0 | Boundary 28, Locked 9, NotFound 90 |
| split_clip | 108 | 51 | 53 | 4 | 0 | Boundary 44, Locked 9 |
| split_cue | 968 | 291 | 677 | 0 | 0 | Boundary 264, Locked 36, NotFound 2, Range 375 |
| start_ai_cut | 4 | 4 | 0 | 0 | 0 |  |
| start_proofread | 4 | 4 | 0 | 0 | 0 |  |
| start_translate | 4 | 4 | 0 | 0 | 0 |  |
| trim_clip | 240 | 69 | 129 | 42 | 0 | Collision 20, Locked 22, Range 87 |
| undo | 6 | 4 | 2 | 0 | 0 | Nothing 2 |
| **all 39** | 7860 | 3627 | 3902 | 331 | 0 | |

14888 changes with undo, redo and the jump back; 0 kinds of failure

## 原版 1.3.3

| command | inputs | accepted | refused | left open | failed | reasons for refusing |
|---|--:|--:|--:|--:|--:|---|
| add_cue | 192 | 50 | 142 | 0 | 0 | Locked 10, Range 132 |
| checkout | 2 | 0 | 2 | 0 | 0 | Nothing 2 |
| clipboard_copy | 42 | 24 | 18 | 0 | 0 | Locked 10, Nothing 8 |
| clipboard_paste | 338 | 125 | 213 | 0 | 0 | Collision 95, Nothing 118 |
| copy_selection | 504 | 192 | 312 | 0 | 0 | Collision 228, Locked 84 |
| delete_cues | 38 | 32 | 6 | 0 | 0 | Locked 2, NotFound 2, Nothing 2 |
| delete_gain_key | 120 | 4 | 116 | 0 | 0 | Locked 24, NotFound 92 |
| delete_selection | 42 | 35 | 7 | 0 | 0 | Locked 7 |
| delete_video_key | 174 | 6 | 168 | 0 | 0 | Locked 16, NotFound 152 |
| deliver_job | 242 | 33 | 181 | 0 | 62 | NotFound 2, Stale 179 |
| detach_audio | 12 | 9 | 3 | 0 | 0 | Locked 1, NotFound 2 |
| edit_word | 192 | 66 | 126 | 0 | 66 | Locked 15, NotFound 67, Range 44 |
| merge_cues | 24 | 15 | 9 | 0 | 0 | Invalid 6, Locked 1, NotFound 2 |
| move_clips | 246 | 125 | 110 | 11 | 0 | Collision 78, Locked 21, Range 11 |
| move_selection | 504 | 211 | 152 | 141 | 16 | Collision 68, Locked 84 |
| move_to_track | 246 | 64 | 169 | 13 | 0 | Collision 37, Locked 45, NotFound 59, Range 28 |
| redo | 8 | 2 | 6 | 0 | 0 | Nothing 6 |
| relink_asset | 50 | 28 | 14 | 6 | 2 | NotFound 2, Range 12 |
| ripple_end | 366 | 269 | 85 | 12 | 0 | Boundary 79, Locked 3, Range 3 |
| ripple_ranges | 84 | 54 | 14 | 16 | 0 | Range 14 |
| ripple_start | 366 | 269 | 85 | 12 | 0 | Boundary 85 |
| set_caption_ripple | 16 | 8 | 0 | 8 | 0 |  |
| set_cue_interval | 504 | 217 | 274 | 13 | 0 | Locked 90, Range 184 |
| set_gain_key | 600 | 252 | 348 | 0 | 0 | Collision 20, Locked 120, Range 208 |
| set_rate | 156 | 74 | 71 | 11 | 0 | Collision 14, Locked 13, Range 44 |
| set_speaker_lock | 16 | 9 | 0 | 7 | 0 |  |
| set_track_lock | 40 | 16 | 8 | 16 | 0 | NotFound 8 |
| set_translation | 100 | 71 | 27 | 2 | 0 | Locked 7, NotFound 2, Nothing 18 |
| set_video_key | 696 | 544 | 152 | 0 | 0 | Locked 64, Range 88 |
| shift_cues | 240 | 203 | 24 | 13 | 0 | Locked 18, NotFound 6 |
| split_at | 204 | 158 | 42 | 4 | 0 | Boundary 42 |
| split_audio | 162 | 35 | 127 | 0 | 0 | Boundary 28, Locked 9, NotFound 90 |
| split_clip | 108 | 51 | 53 | 4 | 0 | Boundary 44, Locked 9 |
| split_cue | 968 | 291 | 677 | 0 | 0 | Boundary 264, Locked 36, NotFound 2, Range 375 |
| start_ai_cut | 4 | 4 | 0 | 0 | 0 |  |
| start_proofread | 4 | 4 | 0 | 0 | 0 |  |
| start_translate | 4 | 4 | 0 | 0 | 0 |  |
| trim_clip | 240 | 69 | 129 | 42 | 0 | Collision 20, Locked 22, Range 87 |
| undo | 6 | 4 | 2 | 0 | 0 | Nothing 2 |
| **all 39** | 7860 | 3627 | 3872 | 331 | 146 | |

14756 changes with undo, redo and the jump back; 4 kinds of failure

answer/checkout/outcome
  field    outcome
  expected accepted
  actual   Rejected { reject: Reject { code: Nothing, message: "already there" } }
  steps    [{"step":32,"act":"send","command":{"op":"start_job","job":43,"request":{"kind":"proofread","cues":["q1"],"texts":["甲乙丙丁己"]}}},{"step":33,"act":"send","command":{"op":"deliver_job","job":43}},{"step":34,"act":"send","command":{"op":"undo"}},{"step":35,"act":"send","command":{"op":"redo"}},{"step":36,"act":"send","command":{"op":"checkout","node":0}}]

state/checkout/cues[].text
  field    cues[q1].text
  expected "甲乙丙丁戊"
  actual   "甲乙丙丁己"
  steps    [{"step":1,"act":"send","command":{"op":"start_job","job":45,"request":{"kind":"proofread","cues":["q1"],"texts":["甲乙丙丁己"]}}},{"step":2,"act":"send","command":{"op":"set_translation","cue":"q1","text":"typed"}},{"step":3,"act":"send","command":{"op":"deliver_job","job":45}},{"step":4,"act":"send","command":{"op":"undo"}},{"step":5,"act":"send","command":{"op":"redo"}},{"step":6,"act":"send","command":{"op":"checkout","node":0}}]

answer/deliver_job/outcome
  field    outcome
  expected refused: Stale (nothing the result was made for is left)
  actual   Committed { revision: 1 }
  steps    [{"step":107,"act":"send","command":{"op":"start_job","job":22,"request":{"kind":"translate","cues":["r1","h1"],"texts":["m1","m2"]}}},{"step":108,"act":"send","command":{"op":"deliver_job","job":22}}]

answer/relink_asset/outcome
  field    outcome
  expected refused: Locked (a locked picture lane would change)
  actual   Committed { revision: 1 }
  steps    [{"step":41,"act":"send","command":{"op":"relink_asset","asset":"main","duration_ms":1}}]
