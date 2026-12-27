# 盤點期間新增的測試

240 個 Python 測試檔、2293 個測試函式（參數化後更多），記錄已知缺陷的項目標為 `xfail(strict=True)`；其餘在正常產品上通過，兩個例外見 [限制](mutation-testing-results.md#這些數字的限制)。變異測試平台自己的測試在 `tests/test_mutation_testing.py`，Rust 的 7 個測試檔列在最後。

「守住」是這個檔案目前是幾個變異的第一個抓到者。數字小不代表沒用：同一個錯誤可能先被別的測試抓到。

## AI 任務恢復

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_failed_step_keeps_what_was_there.py` | 某一步失敗時保住結果：文字一個不少、時間合理、順序正確、該確認的列得出來；失敗原因講得清楚。 | 67 |
| `test_a_task_record_tells_the_truth.py` | 辨識任務記錄：不能把金鑰寫進硬碟；當掉、取消、部分完成都要如實記錄；繼續處理時用原本的設定和現在的金鑰；清理快取時不能刪到未完成任務要用的檔案。 | 62 |
| `test_work_resumes_without_reusing_the_wrong_part.py` | 中斷後續跑與分批送出：只重用真的相同的那一段，缺一筆就不收；服務忙時放慢、恢復後加快，順序與內容不變。 | 49 |
| `test_unfinished_work_is_taken_up_where_it_stopped.py` | 沒做完的工作：重試的範圍要對、重開後要接得上、模型只在真的一樣時才重用、等太久要說出來。 | 43 |
| `test_drafts_previews_and_shared_schemes_tell_the_truth.py` | 拖曳預覽、譯文草稿、共用的系列方案、專名線索：畫面上說的要和真正會發生的一致。 | 41 |
| `test_delivery_can_be_finished_after_a_restart.py` | 辨識與斷句都做完、最後交付時程式關閉：重開後要拿回每一句的全部內容，設定或素材換過就不能沿用。 | 36 |
| `test_selecting_joining_and_stopping_are_complete.py` | 全選、併字、換掉字幕後的選取、共用譯文、停止程序：少做一點點都會被看出來。 | 35 |
| `test_settings_and_curves_survive_what_goes_wrong.py` | 設定檔：很多地方同時改也不互相蓋掉、寫到一半失敗不留垃圾、壞了就換回上一份能用的並留下壞的原件；音量關鍵幀：每一刻的音量、只取一段時邊上不跳；長錄音切段：每段不超過上限、一個取樣都不漏、切在安靜處。 | 33 |
| `test_captions_can_be_cut_after_a_restart.py` | 全文辨識與校對做完、正要斷句時程式關閉：重開後用同一份稿子接著做，結果要和沒中斷一樣；素材、設定換過或檔案壞了就不能硬接。 | 32 |
| `test_paid_and_saved_work_is_checked_before_it_is_used.py` | 已付費的辨識、已存下的譯文與片段：確定沒有送達才重送，確定完整才算完成，複製時一樣都不少。 | 27 |
| `test_refusals_and_retries_name_the_right_thing.py` | 拒絕、重試、整理的理由與範圍：該擋的要擋在動手前，該重試的才重試，說出來的要是真的那一個。 | 27 |
| `test_saved_speech_windows_are_reused_safely.py` | 語音辨識逐段存檔後續跑：只有「真的量到時間」而且條件完全相同的段落可以沿用，其他一律重做。 | 27 |
| `test_recovered_work_and_word_places_are_the_right_ones.py` | 找回來的結果、量到的字詞時間、每句字幕拿到的那一段文字：都要是這一份、這一句自己的。 | 26 |
| `test_paid_picked_and_undone_work_is_remembered.py` | 已經付費送出的、使用者挑過或改過的、以及按過復原的：下一步都要記得，不能重來、混用或漏掉。 | 24 |
| `test_unfinished_task_shows_only_verified_parts.py` | 任務中斷後「先看已完成的部分」：只能放進確實完成、內容沒有損壞、而且是目前版本的分片。 | 24 |
| `test_a_lost_result_comes_back_from_what_was_saved.py` | 「恢復已有結果」：只用已經存下來的東西，不重新辨識；使用者後來的修改不可以被蓋掉，資料不對就停下來說明。 | 20 |
| `test_paid_recognition_is_never_paid_twice.py` | 雲端辨識按量收費：每一段聲音只送一次；中斷後只補沒完成的；不確定對方收到沒有時，不自動再送。 | 20 |
| `test_moving_paying_and_retrying_keep_to_the_right_part.py` | 移動、付費請求與重試：只動到該動的那一段，送出前先看有沒有取消，剩下的說明要對得上現在的樣子。 | 17 |
| `test_typed_words_and_partial_translations_are_not_lost.py` | 譯文輸入框：按 Enter 或點到別處就要存，Shift+Enter 換行，Esc 放棄；中斷的任務把各分片的譯文合在一起；手動改詞庫只改到那一個詞。 | 17 |
| `test_paid_adopted_and_measured_facts_are_reused_as_they_are.py` | 付過費的辨識、採用過的建議、量到的時間與停頓：再用一次時內容、狀態、位置都要跟原本一致。 | 15 |
| `test_unfinished_work_is_listed_completely.py` | 沒做完的步驟：每一項都要列出來、對到正確的字幕，重試過或已完成的不再重複要求；做過什麼也照實記下。 | 12 |
| `test_half_finished_and_half_deleted_stay_correct.py` | 做到一半的結果、只刪一半的片段、只聽一條聲音：拿到的是最完整而且沒壞的那份，不該動的那一半不動。 | 9 |
| `test_a_failed_line_can_be_retried_again.py` | 「只重試沒成功的」有一句又失敗時：成功的留下，失敗的那一句之後還能再試，不會被當成「已被編輯」。 | 7 |
| `test_task_record_survives_restart.py` | 程式重開後以同一個任務編號繼續：已付費的雲端請求、完成的階段與快取都不能歸零。 | 5 |
| `test_completion_page_follows_every_decision.py` | 完成頁上的「還有幾項要確認」要跟著使用者的處理走：改字幕、按忽略、撤回忽略，都要立刻重新計算。 | 2 |

## Q/W 與波紋刪除

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_deleting_a_caption_track_is_exact.py` | 刪掉一位說話人的整條字幕軌：只少掉他的句子；他原本填滿的短空隙補上；其他句子的開始時間與內容不動；復原後完全一樣。 | 27 |
| `test_locked_shared_and_kept_things_survive_each_step.py` | 鎖定的片段留在原地、其他照移；共用同一素材的片段不受牽連；最近才用過的快取不清；帶回來的字幕長度正確；整體縮放時正在調的那一條不跑掉。 | 27 |
| `test_ripple_keeps_every_moment.py` | 波紋刪除之後，留下的每一刻，畫面、聲音與字幕都還是原本那一刻。 | 23 |
| `test_menus_orders_and_retried_ranges_name_the_right_thing.py` | 右鍵選單、軌道順序、重試範圍、別人的證詞：說的、做的都要是眼前這一個，不是旁邊那一個。 | 20 |
| `test_an_edit_keeps_every_other_choice.py` | 剪輯時，沒有選到的、鎖定的、以及使用者先前做過的決定都要保留；拖曳時看到的要和放開後一樣。 | 19 |
| `test_closing_a_gap_moves_everything_together.py` | 刪掉時間軸上的空白：後面的畫面、聲音、配樂與字幕一起往前；有鎖定或別的內容擋著就整個不做。 | 14 |
| `test_a_large_step_touches_only_its_own_rows.py` | 一次動很多東西的操作（讀舊工程、整批貼上、刪整條軌道、整批改樣式）：只動該動的，順序不亂，復原後畫面也回到原樣。 | 13 |
| `test_gaps_close_only_when_nothing_is_in_the_way.py` | 播放頭停在空隙時按 Q／W 只收掉空的那一段；有鎖定或關閉波紋同步的字幕、鎖定的音軌擋著就不做。 | 5 |
| `test_locks_hold_for_every_edit.py` | 鎖定的軌道，不管用哪一種剪輯操作都不會變；連動的畫面與聲音永遠對齊。 | 4 |
| `test_sound_taken_off_its_picture_sounds_the_same.py` | 分離音頻、收成嵌套序列、把配樂切成兩段：這些動作都不該改變聽到的內容、音量、淡入淡出。 | 1 |

## Undo/Redo

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_replaced_part_can_always_be_put_back.py` | 重新辨識一小段、AI 重新斷句、清掉空人物、拖曳效果：一步復原就完全回到之前，重做也一樣；寫到一半失敗時，原本的內容一點都不能變。 | 74 |
| `test_a_copied_caption_is_complete_and_separate.py` | 複製貼上的字幕：內容、譯文、逐字時間、樣式一樣都不少，只是換了時間；之後改哪一邊都不影響另一邊，復原後不留痕跡。 | 36 |
| `test_importing_captions_adds_and_takes_back_exactly.py` | 匯入字幕檔、拖動多句字幕：加進來的東西完整，原本的內容一個都不少；復原後每一句、順序和選取都和原來一樣。 | 33 |
| `test_large_changes_are_remembered_row_by_row.py` | 整份字幕一次換掉的操作（自動斷句、分組、匯入）：復原紀錄只存有變的句子，但復原、重做、中途失敗後，每一句都要和完整備份的結果一模一樣，也不把別的操作後來改的內容帶進歷史。 | 20 |
| `test_moves_copies_and_undos_leave_nothing_behind.py` | 移動、貼上、分割後復原、補跑沒完成的部分：連動的聲音、逐字時間、選取與清單都要對，圖片或過期的結果不能蓋掉譯文。 | 20 |
| `test_shorter_media_retries_and_odd_replies_keep_the_rest_right.py` | 換成比較短的影片、合併舊格式的譯文、AI 回覆夾雜雜訊、來源順序亂掉：該對的那一部分仍然要對。 | 19 |
| `test_track_buttons_can_always_be_taken_back.py` | 軌道上的每個開關（顯示、鎖定、靜音、獨奏、改名）：按下去只動那一條軌道，復原、重做、跳歷史、重開都回得來。 | 12 |
| `test_writing_punctuation_never_moves_a_word.py` | 把標點或空格寫進文稿時，每個字仍留在它被說出來的時間；文字真的改了就不能沿用舊時間。 | 11 |
| `test_undo_redo_returns_every_value.py` | 復原回到操作前、重做回到操作後，每一個值都一樣。 | 5 |

## 個人化學習與詞庫

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_glossary_fixes_only_what_it_can_prove.py` | 詞庫修正與聯網查證：只改聽起來一樣、又有根據的字；查證時絕不連到內部網路，也不會因為一個巨大的網頁卡住。 | 54 |
| `test_words_change_only_with_evidence_and_keep_their_time.py` | 校對、詞庫與網路名字：沒有根據就不改；改了以後，每個字仍然對著原來說它的時間；粘貼的資料與私人改寫不會被誤收。 | 50 |
| `test_measured_times_stay_measured_and_odd_input_is_refused.py` | 量好的字時間不能變成估計值，也不能和字幕走散；來源不明、超出範圍或過期的內容要拒絕，不能當成正常的用下去。 | 44 |
| `test_names_and_reviews_survive_a_second_editor.py` | 詞庫與校對頁：兩個人同時改、存檔中又改、合併與刪除之後，確認過的寫法和待處理的建議都不能少，也不能混。 | 30 |
| `test_partial_saves_and_side_effects_reach_every_piece.py` | 只存「改過的部分」、只換「有問題的字」、只複製「選到的屬性」：該動的每一塊都要動到，不該動的不能被連累。 | 25 |
| `test_the_word_box_reads_what_people_write.py` | 術語庫的輸入框：混著寫的清單、標題、表格、文章都要讀對；讀不出來的要說出來；再讀一次自己寫出的內容要一模一樣；按下「記住」寫進去、復原要拿得乾乾淨淨。 | 25 |
| `test_sources_rescues_and_word_lists_are_read_right.py` | 查證網址要能停、救回的字幕只有真的字幕、貼上的詞表一個不漏，素材放上軌道時不疊到別人。 | 20 |
| `test_names_are_applied_only_where_they_belong.py` | 詞庫：擋下的對應不能套用、該改的名字要改對、讀進來的詞不多也不少；以及辨識結束後不留下東西。 | 19 |
| `test_a_correction_is_never_lost_or_misplaced.py` | 改過的字、確認過的寫法、使用者按下的停止：後面的步驟不可以把它們弄丟、放錯位置或當作沒發生。 | 16 |
| `test_building_a_glossary_keeps_only_real_terms.py` | 智能建詞：從網頁與貼上的資料抓出詞，不混進雜訊；AI 只能整理、不能編造；失敗時說出真正原因，原本的候選一個都不少。 | 8 |
| `test_damaged_glossary_is_never_replaced.py` | 詞庫檔壞掉（當機寫到一半、被別的程式改壞）時，任何寫入都不可以把它換成一份空的。 | 5 |

## 其他

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_line_given_to_a_new_person_stays_visible.py` | 叫兔白把一句字幕改成「新的人」說：不管以前隱藏過、刪掉過誰，這句都要照樣看得見，也要在匯出的字幕裡。 | 0 |
| `test_a_marked_word_stays_marked_on_screen.py` | 字幕裡單獨標了顏色的字：畫面與匯出會照標點設定拿掉或補上標點，標色仍要在同一個字上，不能跑到旁邊。 | 0 |
| `test_a_moving_caption_keeps_its_path_when_cut.py` | 字幕加了移動或淡入淡出的關鍵幀後，切成兩句、剪掉句首或中間，留下來的每一刻都要在原來的位置，不能從頭再播一次。 | 0 |
| `test_a_new_track_starts_clean.py` | 刪掉一條音軌後再新建一條：新的那條是全新的，不能沿用被刪掉那條的音量、曲線、獨聽或人聲分離結果。 | 0 |
| `test_a_speaker_set_aside_comes_back_in_place.py` | 把某位說話人忽略、併入別人或標成遊戲聲，之後改回來：字幕要回到原位，時間、譯文、逐字時間、名稱與顏色都不能變。 | 0 |
| `test_cancel_leaves_no_process.py` | 取消匯出後，背景不可以留下還在跑的編碼或解碼程序（歷史問題：取消匯出後程序殘留）。 | 0 |
| `test_changing_what_a_person_is_keeps_everything_else.py` | 說話人用途（主要、遊戲聲、忽略、併入）：只搬這個人的字幕，名稱與外觀原樣帶回，改錯了不留痕跡，隨機改幾次也不會亂。 | 0 |
| `test_everyone_keeps_the_name_people_know.py` | 說話人的名稱：自動編號不會重複、不會因為別人離開而改變；使用者取的名字永遠留住；同名的人在文字稿裡分得出來。 | 0 |
| `test_followers_keep_following_after_a_cut.py` | 圖片或字幕「跟隨」一個會移動的片段之後，剪掉前面、中間或後面，留下來的每一刻都要跟剪之前同一個位置。 | 0 |
| `test_lyrics_matched_to_the_song_reach_the_film.py` | 對齊好的歌詞要真的進到工程裡；之後不管字幕搬到哪裡，每個字的時間都要跟著走。 | 0 |
| `test_one_person_for_the_whole_film_can_be_taken_back.py` | 「确认全片只有一人」：每一句都歸給同一個人，內容、時間、外觀都不變；復原後不留痕跡；之後拆開，字幕要回到原來的人。 | 0 |
| `test_people_an_older_version_hid_come_back_with_every_line.py` | 舊版會自動藏起話少的人。 | 0 |
| `test_sorting_people_can_always_be_taken_back.py` | 說話人管理的「整理」：合成單軌、歸到遊戲聲、併到別人，之後按「恢复原归属」，每一句都要回到本人名下，名稱與顏色照舊。 | 0 |
| `test_sound_settings_move_with_the_cut.py` | 音量曲線、自動閃避、人聲分離都記著「幾秒到幾秒」。 | 0 |
| `test_sung_lines_keep_their_timing_when_exported.py` | 對好 K 軸的歌詞：匯出視窗說會寫成卡拉 OK 標籤的那幾句，檔案裡每一句都要有，字與時間都對；標點設定只影響顯示，不能讓整句的 K 軸不見。 | 0 |
| `test_the_assistant_edits_like_a_person.py` | 請兔白助理改字幕，要和自己動手改一樣：畫面馬上更新、每次修改各是一步、能復原。 | 0 |
| `test_the_last_row_and_the_second_try_are_handled_too.py` | 最後一句、最後一項、第二次再試、只差一格的時候：最容易漏掉的那一個也要照樣正確。 | 0 |
| `test_the_people_board_shows_where_everyone_is.py` | 說話人管理的四個框：把人拖到哪一框，卡片就要在那一框，字幕也要跟著改；繞一圈回來後一切照舊。 | 0 |
| `test_track_rows_are_put_right_on_opening.py` | 工程檔裡的片段資料缺漏或互相矛盾（舊版本寫的、別的程式改過的）：打開後長度、速度與位置必須一致，最後一段也一樣；編號重複或種類不對就不能打開，免得改到別的片段。 | 0 |
| `test_translation_batches_cover_every_line_once.py` | 送去翻譯的每一批：要翻的字幕恰好各出現一次，不超過上限，旁邊附上該有的前後文，也不附多餘的。 | 0 |
| `test_undone_style_stays_undone.py` | 復原過的樣式修改不可以隨著下一次修改再回來（歷史問題 F29）。 | 0 |
| `test_who_spoke_is_only_restored_from_its_own_film.py` | 從舊的說話人紀錄找回字幕：只用這部影片自己的紀錄，已經校對過的字不動，該請使用者確認身份時才請。 | 0 |

## 匯出邊界

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_small_answers_land_on_the_right_line.py` | 小工具的答案要落在對的那一列：混元翻譯按編號對回字幕、不多給不亂給；字幕時間紀錄寫得出每一步改了哪幾句；同一位置反覆跳轉會停手；單一片段音量按時間排好；某一刻的畫面只準備那一刻看得到的素材。 | 59 |
| `test_other_editors_get_the_same_cut.py` | 匯出給別的剪輯軟體（Premiere 的 XML、Resolve 的 OTIO、SRT）：反過來讀匯出檔，每個片段都要在原本的位置、放原本那段素材。 | 42 |
| `test_the_right_encoder_and_queue_state.py` | 匯出：只使用這台電腦真的能用的編碼器；背景佇列每一筆的狀態、重試與完成通知都要對。 | 41 |
| `test_exported_files_and_saved_answers_stay_complete.py` | 匯出的檔案讀回來一句不少、時間不亂；匯出佇列重開後還在；存著的答案只給真的同一件事用。 | 37 |
| `test_overlays_appear_on_their_own_frame.py` | 匯出時疊上去的動畫字幕：每一格都要疊在自己那一刻，不能早一格、晚一格或少第一格。 | 33 |
| `test_fast_export_copies_only_the_right_pictures.py` | 快速匯出直接複製未改動的畫面：每一格都要是該放的那一格，而且只能複製能獨立播放的完整段落。 | 32 |
| `test_every_picture_is_shown_on_time.py` | 拼接匯出前要確認每格畫面的時間都正確；匯出後要能發現壞掉、重疊或缺少的資料。 | 30 |
| `test_captions_appear_on_exactly_their_frames.py` | 匯出時把整片字幕疊成一條圖片流：每一格看到的都要和「把那一刻該出現的字幕逐張疊起來」完全一樣；不重複壓同一張圖；取消會停；片段開頭只往前多讀一點點，但一定讀得到要的那一格。 | 26 |
| `test_exported_cuts_show_the_very_pictures_that_were_kept.py` | 匯出剪輯：每一刀都要接到正確的那一格原片；不能精確切開時要改走較慢但正確的路，不能硬切。 | 24 |
| `test_every_exported_picture_comes_from_the_right_moment.py` | 分段匯出：每一格畫面都要來自時間軸那一刻的片段；沒字幕的段落才可以不畫字幕；分段接回來一格不少、時間不跳。 | 22 |
| `test_damaged_doubled_and_odd_inputs_are_noticed.py` | 壞掉的附件、多出來的內容、重複的軌道名、不支援的設定：要看得出來，不能安靜地吞掉或照做。 | 20 |
| `test_limits_and_leftovers_are_read_correctly.py` | 臨界的一格與剩下的東西：剛好拖到開頭、剛好接上的空隙、一樣長卻被改過的附件、句子以外的時間、打不開的編輯框、不夠用的顯示記憶體、只記得「哪些查過了」的重查。 | 20 |
| `test_what_was_undone_or_removed_stays_that_way.py` | 失敗、復原、移除之後：最後一條字幕不會少，審核標記回到原樣，移除的匯出不會重開又出現；損壞但大小相同的識別證據認得出來；詞庫重新匯入不會改掉自己確認過的名字。 | 18 |
| `test_a_broken_film_is_never_called_finished.py` | 匯出完成前的成片檢查：好的影片一定放行、寫出的資訊正確；少一段、多一段、壞一塊、少了聲音的影片不能當成完成。 | 14 |
| `test_a_replaced_file_or_a_long_drag_is_one_honest_step.py` | 重新連結素材、一直拖著字幕、匯入字幕、AI 重新斷句：畫面上看到的要跟著變，按一次復原就完全回到之前。 | 14 |
| `test_an_export_uses_what_was_there_when_it_began.py` | 匯出字幕：用的是按下匯出那一刻的內容，之後再改也不影響；匯出程序當掉、卡住或取消時說得出原因、不留下程序與暫存檔，也不動到別人的檔案。 | 12 |
| `test_the_time_of_every_picture_is_read_from_the_film_itself.py` | 錄影檔的時間：每一格的時間要和檔案裡寫的一樣；壞掉、不完整、時間不規則的檔案不能當成規則的來用。 | 11 |
| `test_every_subtitle_file_says_what_the_screen_says.py` | 匯出字幕檔：每種格式、每種語言、每種分檔方式，別的程式讀到的時間、文字、順序都和畫面上一樣；事先列出的檔名就是真正寫出的檔名。 | 8 |
| `test_ten_bit_export_stays_ten_bit.py` | 匯出設定選了 10 位元，就算改用系統內建的硬體編碼器也要是 10 位元，不能悄悄變成 8 位元。 | 2 |

## 取消、子程序與資源回收

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_waiting_stopping_and_mixing_say_what_happened.py` | 等待、停止與混音：停不下來的要真的停、說出來的要是真的那一步；同一份結果不重複，音量改哪條就是哪條。 | 40 |
| `test_background_work_steps_aside_and_ends.py` | 背景工作：取消後程序真的結束、不會卡住也不會多等；播放或拖曳時讓路、結束後立刻接著做；同一張顯示卡一次只給一個模型用，用完會放開；卡死的匯出才停，慢但有動靜的不停。 | 39 |
| `test_failures_and_leftovers_are_told_apart.py` | 失敗要說失敗、停止要真的停、別人的東西不能當成自己的：畫面編碼、匯出佇列、復原檔、聲紋、譯名。 | 14 |
| `test_recognition_ends_with_the_true_outcome.py` | 辨識在獨立程序裡跑。 | 14 |
| `test_helper_programs_always_give_an_answer_or_go_away.py` | 背景程序（整理字幕資料的、跑辨識模型的）：答案一定是這次要求的；壞掉、卡住、取消之後不留下程序，下一次照樣能用。 | 13 |
| `test_cleaning_the_cache_never_touches_your_files.py` | 自動清理快取：該清的清掉、還會用到的留下，使用者自己放進去的、換過內容的、用連結指到別處的東西一律不碰。 | 12 |
| `test_cleaning_up_never_removes_someone_elses_file.py` | 清理匯出暫存與快取時，只刪程式自己放的東西；名字一樣、位置奇怪、內容多出來的，一律留著。 | 11 |
| `test_a_film_made_in_parts_is_the_same_film.py` | 分段同時壓制：接起來的影片要和一次壓完的一模一樣——每一格都在、順序對、跨接縫的字幕不斷、聲音沒有接痕；任何一段失敗或按了取消，舊的成片原封不動，也不留下暫存檔與程序。 | 10 |

## 字幕 ID 與字幕拼接

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_polishing_a_translation_never_loses_a_line.py` | 精翻（直譯→審校→潤色）與字幕來源：任何一批失敗、回覆不完整或中途取消，每一句都還有可用的譯文，而且說得出哪幾句沒有潤色。 | 65 |
| `test_a_cut_in_the_text_lands_where_it_is_heard.py` | 在文字中間切開字幕：切點要落在聽得到的地方（停頓的正中間）；切不開的不硬切並給出可行的選擇；兩邊都有字、都夠長；只能估算時要說明是估算；切完再復原一切如初。 | 57 |
| `test_caption_index_agrees_with_a_plain_list.py` | 字幕索引樹是為了讓長片剪輯夠快；答案必須和「把整份清單重做一遍」完全一樣。 | 49 |
| `test_tidying_keeps_every_word_and_its_time.py` | 整理下載字幕：標籤拿掉、重新斷句，但每個字和它的時間都要留著；沒選到的不動，復原後一模一樣。 | 36 |
| `test_a_large_project_returns_to_quick_editing.py` | 大工程被某個功能改成一般模式之後，等使用者停手就要自動換回快速模式；內容、復原和正在做的事都不能受影響。 | 30 |
| `test_a_lock_also_holds_for_the_small_edits.py` | 鎖定要連小動作也擋得住：刪掉或停用一個片段、改效果、停格；波紋刪除時鎖住的人不只字幕留著，他的譯文也要留著；使用者鎖住時間的字幕，不能為了讓下一句提早開始而被縮短。 | 27 |
| `test_long_projects_edit_like_short_ones.py` | 長工程（64 條字幕以上）用另一套字幕結構編輯；同一段內容的剪輯結果必須和短工程一樣。 | 27 |
| `test_captions_find_their_place_after_every_rearrangement.py` | 畫面重新排列、搬到別的軌、或回到完整錄影之後，字幕、播放位置與精彩片段的檢視範圍都要對到正確的時間。 | 25 |
| `test_every_word_stays_with_its_sound.py` | 不管字幕怎麼移動、切開、合併、波紋刪除、復原，每個字的時間都要跟著它原本的聲音走。 | 21 |
| `test_a_quick_edit_equals_the_ordinary_one.py` | 大工程的快速路徑（只換被改到的幾句）和一般路徑必須得到完全一樣的字幕、字詞時間、復原結果與編輯歷史。 | 16 |
| `test_overlapping_lines_are_handled_the_same_in_a_large_project.py` | 兩個人說話有一點重疊時，前一句會提早讓位。 | 16 |
| `test_what_changed_between_two_caption_versions.py` | 長片用「版本」存字幕：兩版之間哪幾句變了、讀某一列時間、復原時保留使用者另外改的東西，都要和直接比對整份資料一樣。 | 16 |
| `test_making_the_cut_again_brings_the_right_lines.py` | 換一組精彩片段再生成一次：新片段要有自己的字幕；剪幾次都能完整回到原本的錄影。 | 14 |

## 字幕與音訊時間映射

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_the_playhead_stays_on_the_same_picture.py` | 剪輯後播放頭要留在同一格畫面、標記不會重複也不會跑掉、放到畫布上的圖片要是它自己的大小與位置。 | 95 |
| `test_every_moment_maps_to_the_right_source.py` | 片段的時間換算：畫面、聲音、字幕、匯出都靠它決定「這一刻要看素材的哪裡」。 | 80 |
| `test_timing_tools_follow_the_measured_voice.py` | 「智能修軸」與刀片吸附：以量到的語音為準，不製造重疊，不改到沒選的句子，也不切在字的中間。 | 79 |
| `test_waveform_clicks_set_the_right_times.py` | 「精確打軸」：直接在波形上點、拖，設定字幕的開始與結束。 | 66 |
| `test_heard_text_goes_to_the_right_caption.py` | 另一套辨識聽到的整段文字，要依時間切給正確的字幕：不能少字、不能重複、不能拿隔壁句的話來比對。 | 43 |
| `test_film_time_and_source_time_agree_everywhere.py` | 時間軸時間與原片時間互換、從某處往後全選、拖曳複製：每一段、每一軌都要對。 | 42 |
| `test_background_work_keeps_its_promises.py` | 在背後默默做的事：打字草稿定時存一份，詞庫索引壞了照樣存得進去，取消的匯出標成已取消，翻譯快取滿了只丟最舊的，已補完的翻譯不再提醒，兩筆金額不會加成一筆，波形上看得到選中的字幕。 | 33 |
| `test_each_caption_gets_its_own_part_of_what_was_heard.py` | 一段很長的辨識文字分給好幾句字幕核對：每句只拿自己那一段，接起來剛好是整段，不漏、不重複、不把英文字或玩家 ID 切開。 | 27 |
| `test_paths_nobody_walked_before.py` | 以前完全沒有測試走過的產品路徑：匯出寫不進去時要停下來、錯誤的匯出範圍要擋下、編輯被拒絕時專案不變、刪除之後選到旁邊那一條、過長的字幕分窗後一個字都不少。 | 19 |
| `test_combining_or_retrying_drops_nothing.py` | 合併、貼上、重新排隊、放進空位：做完之後該有的一樣不少，也不會放錯地方。 | 5 |

## 工程交易（本倉庫由 Python 實作）

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_highlights_make_the_cut_they_promise.py` | 精彩片段：按「生成剪輯」得到的就是選的範圍，字幕跟著聲音走；回到完整錄影時一個字、一毫秒都不少。 | 50 |
| `test_a_failed_edit_leaves_no_trace.py` | 一次編輯不是整個成功，就是完全沒發生：中途失敗後，工程、選取、畫面索引都要和之前一模一樣，下一次編輯也要正常。 | 38 |
| `test_the_picture_is_made_from_the_current_project.py` | 預覽、匯出、存檔用的快照是一步一步更新的；每一步之後都必須和「從頭重新讀一次工程」完全一樣，否則畫面或檔案會停在舊的內容。 | 24 |
| `test_a_limit_is_exactly_where_it_is_said_to_be.py` | 規則寫的是「最多」「一半以上」「結束不晚於開始」，剛好等於的那一個要算對邊：差一個就會多送一次付費請求、留下沒有內容的片段，或把使用者已經決定過的剪輯候選當成新的。 | 7 |
| `test_every_later_change_reaches_the_file.py` | 打開工程後一路改、一路存：每一次存出來的檔案，都要有到那一刻為止的每一項修改，不多也不少。 | 5 |

## 工程持久化

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_saved_scheme_knows_the_right_people.py` | 常用方案跨集記住說話人、字幕顏色、斷句習慣：不能把甲認成乙，沒把握時要請使用者確認，使用者沒勾的不能存。 | 45 |
| `test_saving_waits_for_the_file_and_settings_are_kept.py` | 正式存檔要等檔案真的寫好（或說出失敗），使用者改過的設定要一個不少地留下來。 | 43 |
| `test_a_file_changed_elsewhere_is_never_overwritten.py` | 詞庫檔可能同時被別的程式改過；匯出的暫存檔可能被換成別的東西。 | 36 |
| `test_a_project_card_brings_back_what_was_lost.py` | 專案庫打開一個不完整的舊工程時（字幕沒存進去、素材長寬是 0），要從它自己留下的檔案找回來；完整的工程不能被舊資料蓋掉。 | 26 |
| `test_a_large_project_keeps_every_side_note.py` | 大工程只在需要時才解開附帶資料（譯文、檢查結果、設定…）。 | 25 |
| `test_every_project_field_survives_saving.py` | 存檔後重新打開，工程的每一個欄位都要還在（歷史問題：工程儲存落掉欄位）。 | 21 |
| `test_every_setting_is_kept_or_explained.py` | 設定：使用者改了什麼就存什麼；不能用的值要說出來，不可以安靜地換掉，也不可以連累別的設定。 | 20 |
| `test_unusual_text_survives_every_way_of_saving.py` | 少見的文字、符號與數字，用一般存檔、精簡存檔（有沒有加速套件都一樣）與復原檔，讀回來都要一模一樣。 | 17 |
| `test_saving_in_any_order_keeps_the_last_version.py` | 按儲存、繼續改、復原、磁碟偶爾寫不進去——任意順序之後：檔案是最後一次存成功的版本，畫面說「已保存」時檔案就一定和現在一樣，每次儲存都有回音。 | 13 |
| `test_a_film_keeps_its_real_length_and_a_drag_shows_what_it_does.py` | 影片的長度就是檔案的長度，不會因為剪輯而改變；拖曳時看到的和放手後的一樣；採用審核建議可以完整復原。 | 7 |
| `test_a_fade_stays_on_the_piece_it_was_put_on.py` | 片段切成幾段後，淡入、淡出或轉場設在哪一段的哪一端，就留在那裡；之後編輯別的東西不能讓它換地方。 | 1 |

## 快取

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_small_clocks_agree_with_the_plain_answer.py` | 時間軸上各種快速算法，都拿最笨但一定對的算法來對：找還沒結束的片段、片段對齊到來源格線、進出點、吸附的先後、音量曲線的每一刻、長片分段後的編號、預覽暫存什麼時候可以換上去。 | 85 |
| `test_opening_a_project_reads_what_is_on_disk.py` | 打開工程：讀到的永遠是磁碟上現在的內容；大檔、小檔、背景讀取、記憶體裡留著的那份，結果都一樣。 | 49 |
| `test_cached_preview_is_never_an_old_picture.py` | 預覽快取：只要畫面會不一樣，就不能拿舊的那塊來播；畫面沒變的地方不必重算。 | 39 |
| `test_what_is_kept_or_refused_is_exactly_right.py` | 做到一半的成果、快取、批量修改、數字寫法、刪除與復原：該留的一個不少，該拒絕的一定拒絕，沒動到的保持原樣。 | 36 |
| `test_source_waveform_is_the_right_sound.py` | 來源素材的波形：畫的是那個檔案、那條音軌、那段時間；檔案換了要重畫；快取壞了要重新算，不能從此畫不出來。 | 25 |
| `test_shared_results_are_made_once_and_kept_in_bounds.py` | 共用的暫存（預覽、波形、背景算好的畫面）：同一個結果只算一次、失敗不會留下壞結果、超過上限先丟最久沒用的、正在用的不丟、檔案不見了就重做。 | 23 |
| `test_waveform_shows_sound_where_it_is.py` | 波形要畫在聲音真正發生的時間：放到多大、讀哪一段、生成到一半、取消後重來都一樣。 | 21 |
| `test_drafts_saves_and_graphs_stay_true_when_things_change.py` | 自動保存的檔案被清掉、草稿剛救回來、片段只有部分字有時間、影片換成比較短的：存下來與畫面上的都還是真的。 | 12 |
| `test_a_damaged_cache_never_gives_wrong_content.py` | 快取檔壞了（寫到一半被關掉、磁碟出錯、被別的程式改過）只能當作沒有，重新計算；不能拿出錯的內容，也不能讓工作失敗。 | 10 |

## 時間軸剪輯

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_dragged_tracks_and_edited_pictures_go_back_exactly.py` | 拖曳字幕軌、改片段畫面、時間軸上找附近的片段：只動該動的，鎖定的不動，找到的一個都不少，復原後一模一樣；每句實際聲音的起訖和可靠程度照量到的說。 | 51 |
| `test_an_ai_cut_keeps_everything_when_done_again.py` | AI 剪輯稿：編到時間軸後，畫面要是稿子寫的那樣；讀回來再編一次，時間軸不能變；給 AI 看的時間表要說實話。 | 37 |
| `test_a_nested_sequence_loses_nothing.py` | 把幾個片段收成嵌套序列：裡面的片段、轉場、名稱與時間都完整；裡面改短了，外面的片段跟著改；復原後和原來一樣。 | 34 |
| `test_a_transition_shows_both_sides_correctly.py` | 轉場期間，前一段要自然播下去、後一段要提早進來，兩邊都不跳格、不讀到素材外面。 | 31 |
| `test_the_timeline_finds_what_is_there.py` | 時間軸上「這裡是哪一段、有哪些候選片段與標記」的快速查詢，要和一段一段慢慢找的答案相同；每次編輯後也一樣。 | 31 |
| `test_a_sound_can_only_grow_into_free_space.py` | 單獨的聲音片段拉長、縮短：只能長到素材盡頭或旁邊的片段，別的軌道一動也不動，復原後完全一樣。 | 30 |
| `test_linking_trimming_and_retrying_land_exactly.py` | 關聯、修剪、定格、貼上、重試：結果要剛好落在使用者指定的地方，沒有指定的東西一樣都不能少。 | 29 |
| `test_touching_is_not_overlapping.py` | 時間軸上「剛好相接」和「重疊 1 毫秒」是兩回事：貼著前後片段放進去要成功，壓到 1 毫秒就要換軌或拒絕；播放頭正好停在片段的頭尾時，往後選取、裁掉前後、拉長聲音，都不能多算或少算那一段。 | 21 |
| `test_cuts_caches_and_deletions_carry_the_right_parts.py` | 剪過的片段、別部影片的快取、刪掉的字幕、讀回檢查：該帶走的一起帶走，不該用的不能拿來用。 | 19 |
| `test_a_lock_holds_at_every_other_way_in.py` | 鎖定的軌道，從比較少走到的入口也動不了：聲音長度、音量關鍵幀、轉場、分離聲音、停格、貼上、混音器、波紋刪除。 | 15 |
| `test_inserting_pasting_and_cutting_refuse_what_cannot_fit.py` | 加入素材、貼上、切句、做靜止畫面：放不下或已經不存在的，要說清楚並且什麼都不改；放得下的剛好落在該在的位置。 | 14 |
| `test_the_last_one_counts_as_much_as_the_first.py` | 最後一句、最後一段、最後一個字也要算：匯出不能漏掉最後一句，衝突或鎖定只發生在最後一個時也要擋下來。 | 14 |
| `test_a_clip_is_as_long_as_its_sound.py` | 聲音比畫面晚開始的檔案、改過速度的片段、好幾條聲音的檔案：每一段在時間軸上的長度與位置都要對。 | 11 |
| `test_the_same_cut_by_any_way_gives_the_same_film.py` | 同一段刪除，不管用 Q/W、波紋刪除還是文稿粗剪來做，畫面、聲音、字幕、入出點與標記都要一樣，而且都能一步復原。 | 2 |

## 智慧聽校

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_suggestion_never_changes_more_than_allowed.py` | 智能校對的建議：沒打開的開關（標點、口吃）絕不能被改；沒有證據不能多字或少字；數字、專有名詞、正常語氣詞不動；有證據的真正修正才放行。 | 42 |
| `test_what_was_ignored_stays_ignored_and_lines_stay_together.py` | 智能校對清單：原文和它的譯文排在同一組、按時間排；忽略過的建議不再出現（同一個字換個來源也一樣），但文字改了、換了譯文層就要重新問；存下來的校對紀錄重開後一字不差。 | 32 |
| `test_ai_corrections_stay_within_what_was_heard.py` | AI 校對只能改「有根據的局部錯字」。 | 26 |
| `test_what_a_file_or_a_sound_really_holds.py` | 從素材與工程本身讀出來的事實：長度、影格率、編碼器能不能用、句子說到哪裡、數字有沒有被切開。 | 13 |
| `test_leftover_single_characters_join_their_sentence.py` | 被切在外面的孤字接回自己的那句：只接同一個人、前後緊鄰的兩句；字一個都不少，時間取兩句的頭尾。 | 12 |
| `test_one_change_leaves_its_neighbours_alone.py` | 改一句、貼一段、剪短一個：旁邊沒有動到的建議、軌道、文字和時間都要維持原樣。 | 12 |
| `test_only_lines_that_belong_together_are_refined_together.py` | 逐句精修會把連在一起的幾句合成一段交給 AI。 | 11 |
| `test_an_ai_line_break_is_used_whole_or_not_at_all.py` | AI 斷句：某一段的答案不能用時，那一段整段用回原本的斷法，其他段照用 AI 的；絕不會出現一句混用兩邊。 | 8 |
| `test_edges_of_captions_batches_and_queues.py` | 最後一格的字幕、鎖定的時間、送出的批次大小、編輯到一半的匯出、排隊的匯出工作：邊界上的那一個也要對。 | 7 |
| `test_ai_review_never_hides_unfinished_work.py` | AI 校對只完成一部分、整批失敗，或跑到一半規則改了，畫面不能當成全部完成。 | 4 |
| `test_the_last_check_gives_back_every_word.py` | 送出辨識結果前的最後核對：前面的整理不管怎麼弄壞字幕（漏字、重複、改數字、換人、時間亂跑），送出的每個人說的話都和識別原文一字不差。 | 3 |
| `test_locked_captions_are_not_refined.py` | 使用者鎖定的字幕不可以被 AI 斷句改寫，也不需要送出去（歷史問題：鎖定字幕被重新處理）。 | 1 |

## 檔案恢復

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_rescue_never_loses_or_moves_a_line.py` | 字幕救援：給使用者的檔案裡，每一句都要在、時間要對；做不到就要停下來說明，不能交出少了東西的檔案。 | 83 |
| `test_editor_draft_file_is_never_lost_or_revived.py` | 打字草稿檔：新的一份寫好之後才刪舊的；使用者已經放棄的草稿不能又冒出來。 | 62 |
| `test_leaving_a_project_never_loses_work.py` | 關視窗、開別的工程之前的「保存／不保存／取消」：保存了才走、取消就原封不動、不保存才丟掉，而且只丟這個視窗自己的備份。 | 59 |
| `test_users_files_when_another_program_interferes.py` | 使用者自己的檔案（設定、樣式、記憶…）損壞、被別的程式占用、或剛寫到一半時會怎樣。 | 51 |
| `test_recognition_evidence_is_never_lost_or_swapped.py` | 工程旁邊的「識別證據」附件（逐字時間等）：壞了要認得出來、能從別的完整存檔救回，而且絕不拿別的內容頂替。 | 50 |
| `test_what_is_offered_for_recovery_is_current.py` | 工程檔的讀寫把關：別的程式改過就不蓋掉、而且說得出來；要復原的備份必須是這支工程、這個檔、而且之後沒再變過；存檔用的複本和原本完全脫離，裡面不夾帶活的畫面物件。 | 43 |
| `test_history_shows_every_kind_of_work.py` | 工程的處理紀錄：畫面說得出名字的每一種工作、結果與來源，記下之後都要看得到。 | 25 |
| `test_history_returns_to_every_step.py` | 編輯歷史可以跳回任何一步，包括復原後改走別條路而留下的分支，存檔重開後也一樣。 | 20 |
| `test_which_save_replaces_a_lost_project.py` | 工程檔打不開時：怎麼稱呼它的狀況、先給哪一份、換回去之前有沒有核對。 | 19 |
| `test_every_timing_change_is_on_record.py` | 時間修改紀錄：把紀錄從頭照做一遍，要得到和工程一模一樣的時間——每一步、復原、重做、刪除都不能漏，磁碟暫時寫不進去也不能少一行。 | 12 |

## 翻譯提交

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_amounts_in_a_translation_are_the_same_amounts.py` | 譯文裡的數字、金額與百分比必須和原文是同一個量；寫法不同（萬／million／逗號小數）不算錯，數值或幣別不同就要抓出來。 | 44 |
| `test_translations_and_copies_follow_the_right_line.py` | 譯文與副本：選單、快捷鍵、草稿、重翻與貼上，都只碰指定的那一句；做不成時原樣留著並說得出原因。 | 39 |
| `test_one_line_can_be_translated_again.py` | 「重翻此句」：只動那一句。 | 20 |
| `test_translation_asks_for_the_right_lines.py` | 翻譯只送出該翻的句子：匯入的譯文軌與別種語言的軌不當成原文；手改過的不送出或只給建議；停止時照實說明做了多少。 | 16 |
| `test_what_a_person_wrote_outlives_everything_else.py` | 使用者自己寫的內容，不會被稍後才到的東西蓋掉：正在路上的 AI 翻譯、只重試失敗的那一輪、下載來的字幕、失敗的操作、AI 校對。 | 12 |
| `test_marked_words_stay_marked_through_cut_and_join.py` | 譯文裡標了粗體、顏色的字：字幕合併、切開、再合回去之後，標的還是同一批字；譯文一個字都不丟；復原後工程和原來完全一樣。 | 10 |
| `test_a_locked_line_is_not_translated_again.py` | 鎖定的字幕（單句鎖定，或整條軌道鎖定）按「重翻此句」時：不送出、不改字，也不多一步復原。 | 5 |
| `test_unsaved_translation_draft_survives_refresh.py` | 譯文打到一半，畫面重新整理（例如另一條字幕剛翻譯完）時，打到一半的內容不能不見。 | 4 |

## 聲學時間

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_cut_is_offered_only_where_sound_agrees.py` | 哪些位置可以單獨切開：第二個對齊器同意、或那裡真的有停頓才算；時間從哪裡來也要說清楚，估算的不能說成量到的。 | 54 |
| `test_each_syllable_lights_when_it_is_sung.py` | 逐字高亮、停頓空格和字幕格線：每個字亮起的時刻要和唱的時刻一致，壞掉的時間資料不能硬用。 | 45 |
| `test_a_caption_gives_way_only_when_it_may.py` | 兩人字幕短暫重疊時誰讓位：只有「停留太久的尾巴」可以縮短；真的同時說話、使用者鎖定、太短讀不完，都不准動。 | 35 |
| `test_captions_can_be_moved_onto_the_voice.py` | 把整軌字幕對到聲音上：平移、換影格率、兩點拉伸與自動對齊，結果必須真的對到說話的地方；對不上時要老實說。 | 29 |
| `test_a_guess_is_never_called_a_measurement.py` | 對齊時間：每句開頭和結尾要嘛是真的量到、而且落在該落的範圍，要嘛就說沒量到；重試的結果只有在和原本量到的部分對得上時才採用；補零、音量調整後換算回原本的時間不能差一格。 | 25 |
| `test_word_times_survive_a_bad_alignment.py` | 最終字級對齊：停頓在哪裡要量得準，新結果不好時不能丟掉先前量好的字時間，取消後遲到的結果不能寫回字幕。 | 17 |
| `test_the_final_captions_are_checked_as_delivered.py` | 最後交付的字幕：該請人看的地方剛好提醒、壞掉的時間不能存、用原稿重建時不掉字不換人。 | 14 |
| `test_a_cut_moves_only_to_a_real_pause.py` | 沒有量到時間的切點，只會往前移到一個真的停頓的結尾；停頓不清楚、會太短、已經量過、別人的句子都不動。 | 11 |

## 軌道鎖定與多軌聯動

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_moving_and_pasting_lands_where_it_should.py` | 拖動一整組、按 Q／W、複製貼上：落點、刪掉的範圍與貼上的內容，都用另一套獨立的算法核對。 | 105 |
| `test_every_sound_track_is_shown_as_itself.py` | 一個檔案有好幾條音軌時：每一列的波形、名稱與辨識用的音訊，都要是它自己的那一條，而且畫在它真正開始的時間。 | 68 |
| `test_downloaded_captions_follow_the_cut.py` | 匯入下載的影片與字幕後再剪片：每一句要留在說那句話的畫面上；被剪到的要標出來，不能無聲地錯位或消失。 | 62 |
| `test_a_quick_cut_equals_the_ordinary_one.py` | 播放頭切一刀有一條快速做法；切出來的工程、復原與重做，必須和一般做法完全一樣，而且切開不會改變任何一刻的內容。 | 53 |
| `test_selection_changes_only_what_was_picked.py` | 選了哪些東西，刪除、移動、複製就只動那些；其他片段、聲音與字幕一點都不變。 | 42 |
| `test_a_click_takes_the_whole_linked_clip.py` | 點選與取消選取：連動的畫面和每一條聲音一起選上、一起放開；鎖定的軌道選不到，其他片段不受影響。 | 24 |
| `test_locked_unlinked_and_half_done_parts_stay_right.py` | 鎖定的軌道、解除連結的聲音、做到一半的任務、重疊的刪除範圍：每一種都要得到使用者預期的結果。 | 20 |
| `test_moved_held_and_retried_parts_stay_in_step.py` | 移動、定格、轉場、重試：跟著一起變的部分要同步，沒完成的提醒要在真的完成後才消失。 | 11 |
| `test_deleted_sound_stays_silent.py` | 刪掉或停用的聲音不可以再播出來，也不可以混進匯出（歷史問題：播放已刪除音訊）。 | 9 |
| `test_a_long_row_of_edits_leaves_a_sound_project.py` | 連著做十幾步剪輯、改字、換說話人：每一步之後工程都要存得了、匯得出，一路復原回到原點，再一路重做回到最後。 | 2 |

## 關鍵幀與動畫

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_hanging_layer_follows_exactly.py` | 父子連動：綁上、換爸爸、拿掉爸爸都不能讓畫面跳動；沒有失去爸爸的圖層一個值都不能動。 | 51 |
| `test_rescues_notes_and_last_items_are_complete.py` | 救援的說明、確認過的名字、清理、交給別的剪輯軟體、給 AI 看的時間表：最後一項和「沒有放進去的東西」都要交代清楚。 | 36 |
| `test_springs_and_loops_keep_to_their_keys.py` | 關鍵影格的回彈、彈跳、循環、抖動：只在停下來之後作用，不碰還在動的那一段；大小照設定成比例，最後一定回到使用者定的位置。 | 31 |
| `test_moving_many_captions_moves_each_as_asked.py` | 調整字幕的位置、大小、角度：要求什麼，畫面上就是什麼；沒選到的、沒提到的都不能動。 | 27 |
| `test_changing_many_captions_look_changes_only_that.py` | 一次改很多句字幕的樣式：每一句只變使用者改的那一項，其他全部是自己的原樣；復原後一點都不差。 | 17 |
| `test_rare_inputs_and_side_doors_behave.py` | 平常很少遇到的輸入與入口：字幕檔夾著雜訊、滑鼠側鍵、送出後才按取消、素材換成比較短的檔案、付費辨識的熱詞格式不對、放不下的長字幕、合併單字字幕。 | 15 |
| `test_rotation_leaves_scale_curve.py` | 只轉動畫面，不可以動到縮放動畫（歷史問題 F30）。 | 2 |

## 音訊增益與播放映射

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_undo_gaps_and_odd_times_end_in_a_sound_state.py` | 復原、空隙、壞掉的時間、停用的軌道：處理完之後的狀態必須是正常的、說得通的。 | 33 |
| `test_requests_levels_and_shared_positions_follow_what_happened.py` | 送出去的分段、量到的聲音、整組一起動的字幕、搬過來的設定：結果要跟真正發生的事一致。 | 29 |
| `test_spare_copies_refusals_and_cut_files_are_handled_right.py` | 備份只在真的還在時才算數、被服務拒絕的請求要接得上、交給別的軟體的片段一段不少。 | 28 |
| `test_the_music_steps_back_for_the_voice.py` | 背景音樂自動讓位：有人說話時降下去、說完再回來。 | 28 |
| `test_playback_shows_what_the_timeline_says.py` | 播放計畫只是時間軸的索引：任何一刻該出現哪些畫面、哪些聲音、下一個切點在哪裡，都要和時間軸逐格對得上。 | 26 |
| `test_cleanup_sync_and_stopping_do_what_they_say.py` | 清理只碰程式自己的檔案、停止要立刻停、量出來的時間要對；小小的手抖或改動不能弄出錯誤。 | 24 |
| `test_the_volume_window_shows_and_keeps_the_right_level.py` | 軌道音量視窗：旁邊的音量表要顯示那一軌真正的聲音大小（含正在調的音量）；按應用才保存，取消或專案換掉就完全不留。 | 24 |
| `test_reused_results_and_checks_match_what_is_really_there.py` | 重複使用的結果要和現在的內容一致：換了程式就不沿用舊畫面，鏡頭快取一筆不差，變速片段換素材後長度正確，成品聲音規格不對要說出來，預覽裡的空檔一毫秒不多，兩個模型都同意的錯字從後往前改不會錯位。 | 23 |
| `test_failures_limits_and_long_lines_are_exact.py` | 失敗就要說失敗、超出範圍就要拒絕，而且長的一句分開處理時一個字都不能少。 | 22 |
| `test_what_was_saved_or_paid_for_is_reported_truthfully.py` | 說「已保存」就真的在檔案裡；刪掉的欄位不會又回來；付費辨識的結果照原本的時間收下；取消就真的停下來。 | 22 |
| `test_what_you_hear_is_what_you_export.py` | 同一個工程：播放時聽到的、匯出檔案裡的，都要等於「照時間軸把每一段聲音放到它的位置」算出來的，逐個取樣比對。 | 21 |
| `test_only_the_picked_sound_lane_is_heard.py` | 使用者指定一條音軌去辨識或試聽：聽到的必須剛好是那一條。 | 17 |
| `test_audio_export_delivers_or_leaves_nothing.py` | 匯出聲音：成功就是完整、正確的檔案；取消或失敗時，原本的檔案原封不動，也不留下暫存或還在跑的程序。 | 16 |
| `test_copies_checks_and_solo_follow_what_is_really_there.py` | 貼上的字幕、匯出後的核對、獨奏與吸附、重試與存檔時的分塊：都要照工程現在真正的內容，不能照舊的或別條的。 | 15 |
| `test_measured_sound_follows_every_change.py` | 聲音量過或算好以後，只要會改變聽到的東西就得重來；聲音比畫面晚開始的檔案，要照它晚多少播放。 | 12 |
| `test_an_audio_export_can_be_stopped_at_every_step.py` | 匯出聲音時，不管在哪一次檢查「有沒有按取消」時按下去，都要停下來：原本的檔案不動、沒有暫存、沒有還在跑的程序。 | 10 |
| `test_heard_sound_follows_the_buttons.py` | 每條軌道的靜音、獨奏、片段開關與音量怎麼按，試聽與匯出聽到的就是哪些聲音。 | 9 |
| `test_clock_follows_the_latest_jump.py` | 按下暫停（或播放）後、播放器還沒回覆就跳到別處：之後的時間要跟著新的狀態走，不能卡在舊的等待。 | 8 |
| `test_locked_waiting_or_untouched_things_stay_as_they_are.py` | 不該動的就不動：鎖住的軌道不能加轉場或收掉空隙、還在排隊的任務不算中斷、沒改過的譯文不會被當成人工修改；片段不照時間順序存放時，播放清單與交給別的軟體的檔案仍照時間走。 | 7 |

## Rust 合成內核

| 測試檔 | 檢查什麼 |
|---|---|
| `crates/tb-geom/tests/working_views.rs` | Working views (top, front) and picking. Each test names a mistake the unit tests did not notice. |
| `crates/tb-gpu/tests/kept_pictures.rs` | When may a picture that is already on the graphics card be shown instead of the one asked for? Wrong once, and the viewer shows an earlier frame. Like `render.rs`, these need an adapter (the software one will do) and say so when there is none. |
| `crates/tb-paint/tests/drawing_modes.rs` | What a stroke's settings do to the pixels: opacity, recolouring, taps, onion tints and what stays registered. |
| `crates/tb-paint/tests/names.rs` | What is asked for by name is what comes back: pixel layouts, brushes and strokes. |
| `crates/tb-scene/tests/views.rs` | Scenes and views that cannot be drawn are refused; the largest and widest ones that can be are not. |
| `crates/tb-vector/tests/cut_position.rs` | Cutting a curved shape with a straight edge puts the corner where the curve really crosses it, wherever on the layer the shape stands. |
| `crates/tb-vector/tests/output_size.rs` | Which output sizes are drawn and which are refused, right at the edges. |
