## Campaigns

| campaign | seed | batches | sequences | effective changes | answers without change | changes/s per worker | failed sequences |
|---|--:|--:|--:|--:|--:|--:|
| L1 | 1001 | 178 | 1780 | 185,436 | 47,938 | 75 | 7 |
| M1 | 3001 | 215 | 2150 | 224,355 | 58,736 | 46 | 2 |
| M2 | 4001 | 5 | 50 | 2,200 | 467 | 2 | 0 |
| N1 | 6001 | 531 | 5310 | 583,809 | 149,224 | 32 | 5 |
| N2 | 7001 | 20 | 200 | 7,950 | 1,899 | 1 | 0 |
| d1 | 5001 | 34 | 340 | 40,800 | 9,874 | 27 | 0 |
| F1 | 8001 | 30 | 300 | 32,400 | 8,123 | 32 | 0 |
| F2 | 9101 | 1 | 10 | 800 | 191 | 11 | 0 |
| G1 | 10001 | 177 | 1770 | 194,062 | 49,865 | 24 | 2 |
| G2 | 11001 | 28 | 280 | 14,700 | 3,562 | 3 | 0 |
| H1 | 12001 | 140 | 1400 | 153,298 | 39,708 | 34 | 1 |
| J1 | 14001 | 327 | 3270 | 359,691 | 92,918 | 27 | 1 |
| J2 | 15001 | 33 | 330 | 8,250 | 2,518 | 1 | 0 |
| K1 | 16001 | 270 | 2700 | 297,000 | 76,625 | 33 | 0 |
| LG | 13001 | 58 | 580 | 60,893 | 18,357 | 85 | 1 |
| **all** | | 2047 | 20470 | 2,165,644 | 560,005 | 25 | 19 |

## By size of project

| size | batches | sequences | effective changes | answers without change | changes/s per worker | failed sequences |
|---|--:|--:|--:|--:|--:|--:|
| tiny | 723 | 7230 | 433,663 | 126,761 | 119 | 6 |
| small | 715 | 7150 | 1,071,833 | 269,601 | 47 | 11 |
| dense | 522 | 5220 | 626,248 | 155,006 | 17 | 2 |
| medium | 24 | 240 | 19,200 | 4,111 | 10 | 0 |
| large | 56 | 560 | 14,000 | 4,200 | 1 | 0 |
| huge | 7 | 70 | 700 | 326 | 0 | 0 |

## By scenario

| scenario | batches | sequences | effective changes | answers without change | changes/s per worker | failed sequences |
|---|--:|--:|--:|--:|--:|--:|
| mixed | 252 | 2520 | 263,560 | 68,194 | 24 | 2 |
| ripple | 229 | 2290 | 240,470 | 40,059 | 20 | 1 |
| captions | 239 | 2390 | 252,035 | 48,401 | 28 | 2 |
| locks | 224 | 2240 | 236,574 | 84,664 | 26 | 2 |
| rates | 223 | 2230 | 235,550 | 39,209 | 21 | 0 |
| branches | 214 | 2140 | 228,750 | 52,146 | 28 | 0 |
| jobs | 223 | 2230 | 237,920 | 133,909 | 29 | 5 |
| lanes | 209 | 2090 | 223,317 | 46,130 | 30 | 4 |
| texts | 234 | 2340 | 247,468 | 47,293 | 29 | 3 |

## Every operation

| operation | changed the project | answered without change | not sent | failed | refusals by reason |
|---|--:|--:|--:|--:|---|
| undo | 399,895 | 3,985 | 0 | 1 | Nothing 3,951 |
| ripple_start | 200,069 | 18,730 | 0 | 0 | Boundary 7,407, Locked 11,323 |
| ripple_end | 147,685 | 13,287 | 0 | 0 | Boundary 4,860, Locked 8,427 |
| checkout | 121,875 | 1,855 | 0 | 8 | Nothing 1,728 |
| split_at | 108,322 | 17,070 | 0 | 0 | Boundary 15,513, Locked 1,557 |
| split_cue | 89,369 | 3,496 | 0 | 0 | Boundary 146, Invalid 11, Locked 3,321, Range 18 |
| trim_clip | 78,183 | 8,928 | 0 | 0 | Collision 3,084, Locked 4,014, Range 1,830 |
| merge_cues | 77,731 | 7,439 | 0 | 2 | Invalid 4,256, Locked 3,183 |
| ripple_ranges | 69,557 | 2,984 | 0 | 0 | Locked 2,984 |
| copy_selection | 66,309 | 4,304 | 0 | 0 | Collision 2,825, Locked 1,479 |
| delete_selection | 53,758 | 1,416 | 0 | 2 | Locked 1,416 |
| redo | 53,381 | 36,688 | 0 | 0 | Nothing 36,683 |
| edit_word | 49,021 | 1,879 | 0 | 0 | Locked 1,879 |
| move_selection | 45,675 | 2,329 | 0 | 0 | Collision 1,042, Locked 1,287 |
| shift_cues | 45,448 | 1,577 | 0 | 0 | Locked 1,577 |
| add_cue | 44,624 | 1,319 | 0 | 0 | Locked 1,319 |
| deliver_job | 44,307 | 39,802 | 0 | 1 | Locked 335, Stale 39,467 |
| move_to_track | 43,709 | 6,084 | 0 | 0 | Collision 1,757, Invalid 6, Locked 4,321 |
| clipboard_paste | 43,516 | 3,008 | 0 | 0 | Collision 1,559, Locked 1,143, Range 306 |
| detach_audio | 40,604 | 8,014 | 0 | 0 | Locked 3,786, NotFound 4,228 |
| set_translation | 40,333 | 1,647 | 0 | 0 | Locked 1,494, Nothing 153 |
| set_cue_interval | 39,986 | 1,317 | 0 | 0 | Locked 896, Range 421 |
| move_clips | 34,986 | 4,826 | 0 | 0 | Collision 1,978, Locked 2,347, Range 501 |
| set_track_lock | 29,709 | 0 | 0 | 0 |  |
| set_rate | 28,795 | 1,628 | 0 | 0 | Collision 602, Locked 1,026 |
| relink_asset | 23,603 | 352 | 0 | 4 | Locked 352 |
| set_speaker_lock | 21,516 | 0 | 0 | 0 |  |
| split_audio | 21,338 | 1,022 | 0 | 0 | Boundary 183, Locked 839 |
| set_gain_key | 19,926 | 1,231 | 0 | 0 | Collision 3, Locked 1,185, Range 43 |
| set_video_key | 18,599 | 874 | 0 | 0 | Locked 874 |
| set_caption_ripple | 18,511 | 0 | 0 | 0 |  |
| split_clip | 16,060 | 804 | 0 | 0 | Boundary 423, Locked 381 |
| delete_cues | 13,435 | 505 | 0 | 0 | Locked 505 |
| delete_gain_key | 8,587 | 130 | 0 | 1 | Locked 130 |
| delete_video_key | 7,222 | 160 | 0 | 0 | Locked 160 |
| check_copy | 0 | 10,034 | 5,789 | 0 |  |
| clipboard_copy | 0 | 48,705 | 0 | 0 | Locked 1,948, Nothing 2,037 |
| copy_project | 0 | 11,590 | 0 | 0 |  |
| future_revision | 0 | 5,979 | 0 | 0 |  |
| nothing_to_do | 0 | 56,649 | 0 | 0 |  |
| reopen | 0 | 27,353 | 0 | 0 |  |
| resend | 0 | 20,922 | 0 | 0 |  |
| reused_request_id | 0 | 5,660 | 142 | 0 |  |
| stale_revision | 0 | 22,595 | 0 | 0 |  |
| start_ai_cut | 0 | 41,715 | 0 | 0 |  |
| start_proofread | 0 | 31,433 | 0 | 0 |  |
| start_translate | 0 | 70,540 | 0 | 0 |  |
| wrong_project | 0 | 8,140 | 0 | 0 |  |

## Combinations

2240 of 2304 ordered pairs of operations met directly one after the other.
Never met: `check_copy>check_copy`, `clipboard_copy>nothing_to_do`, `copy_project>nothing_to_do`, `future_revision>nothing_to_do`, `nothing_to_do>add_cue`, `nothing_to_do>check_copy`, `nothing_to_do>checkout`, `nothing_to_do>clipboard_copy`, `nothing_to_do>clipboard_paste`, `nothing_to_do>copy_project`, `nothing_to_do>copy_selection`, `nothing_to_do>delete_cues`, `nothing_to_do>delete_gain_key`, `nothing_to_do>delete_selection`, `nothing_to_do>delete_video_key`, `nothing_to_do>deliver_job`, `nothing_to_do>detach_audio`, `nothing_to_do>edit_word`, `nothing_to_do>future_revision`, `nothing_to_do>merge_cues`, `nothing_to_do>move_clips`, `nothing_to_do>move_selection`, `nothing_to_do>move_to_track`, `nothing_to_do>redo`, `nothing_to_do>relink_asset`, `nothing_to_do>reopen`, `nothing_to_do>resend`, `nothing_to_do>reused_request_id`, `nothing_to_do>ripple_end`, `nothing_to_do>ripple_ranges`, `nothing_to_do>ripple_start`, `nothing_to_do>set_caption_ripple`, `nothing_to_do>set_cue_interval`, `nothing_to_do>set_gain_key`, `nothing_to_do>set_rate`, `nothing_to_do>set_speaker_lock`, `nothing_to_do>set_track_lock`, `nothing_to_do>set_translation`, `nothing_to_do>set_video_key`, `nothing_to_do>shift_cues`, `nothing_to_do>split_at`, `nothing_to_do>split_audio`, `nothing_to_do>split_clip`, `nothing_to_do>split_cue`, `nothing_to_do>stale_revision`, `nothing_to_do>start_ai_cut`, `nothing_to_do>start_proofread`, `nothing_to_do>start_translate`, `nothing_to_do>trim_clip`, `nothing_to_do>undo`, `nothing_to_do>wrong_project`, `reopen>clipboard_paste`, `reopen>deliver_job`, `reopen>nothing_to_do`, `reopen>resend`, `reopen>reused_request_id`, `resend>nothing_to_do`, `reused_request_id>nothing_to_do`, `set_speaker_lock>delete_gain_key`, `stale_revision>nothing_to_do` …
The median pair met 339 times.

## What the generator did not ask, and what was tolerated

| reason | times |
|---|--:|
| manual_mark_lost_when_captions_divide_or_join | 341,339 |
| unpredicted: the length depends on how a source edge was rounded | 78,390 |
| unpredicted: whether a result still counts after a change was taken back | 35,025 |
| adjacent_replaced_words | 23,100 |
| unpredicted: a cut within rounding distance of an edge | 17,655 |
| unpredicted: less than a few source milliseconds are cut out | 9,233 |
| unpredicted: two overlapping clips on one lane under the playhead | 5,176 |
| unpredicted: a trim within rounding distance of the end of the source | 4,242 |
| unpredicted: whether this part of a person's divided translation is empty and may be filled | 4,144 |
| unpredicted: the joined words would run backwards | 2,332 |
| unpredicted: this part of a divided translation may be empty already | 849 |
| unpredicted: captions with equal times are joined in order of identity | 795 |
| unpredicted: which of several captions of one time the translation was made from | 625 |
| unpredicted: a word outside its caption would start before the project | 199 |
| unpredicted: a corrected caption away from all of its words | 105 |
| unpredicted: the correction is not one replaced word | 7 |

## Failures

| signature | sequences | first seen |
|---|--:|---|
| `answer/checkout/outcome` | 8 | L1 batch 51, seed 97ee03778adac894 |
| `answer/relink_asset/outcome` | 4 | L1 batch 79, seed 4f10dabe87d5052a |
| `answer/undo/outcome` | 1 | LG batch 43, seed 82e613af6fdcd022 |
| `invariant/merge_cues/division_keeps_all_text: cues[].translation` | 2 | M1 batch 136, seed e24ad33d58796881 |
| `state/delete_gain_key/audio_tracks` | 1 | M1 batch 142, seed 83fcf708afacd652 |
| `state/delete_selection/audio_tracks` | 1 | G1 batch 3, seed 1e9c211f6a3ed083 |
| `state/delete_selection/video_tracks` | 1 | J1 batch 241, seed 9a9af96c11980176 |
| `state/deliver_job/cues[].translation` | 1 | G1 batch 61, seed 15ef8a1f16f21c02 |
