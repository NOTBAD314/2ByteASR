# 盤點期間新增的測試

155 個 Python 測試檔、1294 個測試函式（參數化後更多），記錄已知缺陷的項目標為 `xfail(strict=True)`；其餘在正常產品上通過，兩個例外見 [限制](mutation-testing-results.md#這些數字的限制)。變異測試平台自己的測試在 `tests/test_mutation_testing.py`，Rust 的 7 個測試檔列在最後。

「守住」是這個檔案目前是幾個變異的第一個抓到者。數字小不代表沒用：同一個錯誤可能先被別的測試抓到。

## AI 任務恢復

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_failed_step_keeps_what_was_there.py` | 某一步失敗時保住結果：文字一個不少、時間合理、順序正確、該確認的列得出來；失敗原因講得清楚。 | 24 |
| `test_a_task_record_tells_the_truth.py` | 辨識任務記錄：不能把金鑰寫進硬碟；當掉、取消、部分完成都要如實記錄；繼續處理時用原本的設定和現在的金鑰；清理快取時不能刪到未完成任務要用的檔案。 | 20 |
| `test_work_resumes_without_reusing_the_wrong_part.py` | 中斷後續跑與分批送出：只重用真的相同的那一段，缺一筆就不收；服務忙時放慢、恢復後加快，順序與內容不變。 | 13 |
| `test_delivery_can_be_finished_after_a_restart.py` | 辨識與斷句都做完、最後交付時程式關閉：重開後要拿回每一句的全部內容，設定或素材換過就不能沿用。 | 11 |
| `test_saved_speech_windows_are_reused_safely.py` | 語音辨識逐段存檔後續跑：只有「真的量到時間」而且條件完全相同的段落可以沿用，其他一律重做。 | 11 |
| `test_captions_can_be_cut_after_a_restart.py` | 全文辨識與校對做完、正要斷句時程式關閉：重開後用同一份稿子接著做，結果要和沒中斷一樣；素材、設定換過或檔案壞了就不能硬接。 | 9 |
| `test_paid_recognition_is_never_paid_twice.py` | 雲端辨識按量收費：每一段聲音只送一次；中斷後只補沒完成的；不確定對方收到沒有時，不自動再送。 | 9 |
| `test_unfinished_task_shows_only_verified_parts.py` | 任務中斷後「先看已完成的部分」：只能放進確實完成、內容沒有損壞、而且是目前版本的分片。 | 9 |
| `test_a_lost_result_comes_back_from_what_was_saved.py` | 「恢復已有結果」：只用已經存下來的東西，不重新辨識；使用者後來的修改不可以被蓋掉，資料不對就停下來說明。 | 6 |
| `test_a_failed_line_can_be_retried_again.py` | 「只重試沒成功的」有一句又失敗時：成功的留下，失敗的那一句之後還能再試，不會被當成「已被編輯」。 | 3 |
| `test_task_record_survives_restart.py` | 程式重開後以同一個任務編號繼續：已付費的雲端請求、完成的階段與快取都不能歸零。 | 3 |
| `test_completion_page_follows_every_decision.py` | 完成頁上的「還有幾項要確認」要跟著使用者的處理走：改字幕、按忽略、撤回忽略，都要立刻重新計算。 | 2 |

## Q/W 與波紋刪除

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_deleting_a_caption_track_is_exact.py` | 刪掉一位說話人的整條字幕軌：只少掉他的句子；他原本填滿的短空隙補上；其他句子的開始時間與內容不動；復原後完全一樣。 | 13 |
| `test_closing_a_gap_moves_everything_together.py` | 刪掉時間軸上的空白：後面的畫面、聲音、配樂與字幕一起往前；有鎖定或別的內容擋著就整個不做。 | 6 |
| `test_ripple_keeps_every_moment.py` | 波紋刪除之後，留下的每一刻，畫面、聲音與字幕都還是原本那一刻。 | 6 |

## Undo/Redo

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_replaced_part_can_always_be_put_back.py` | 重新辨識一小段、AI 重新斷句、清掉空人物、拖曳效果：一步復原就完全回到之前，重做也一樣；寫到一半失敗時，原本的內容一點都不能變。 | 25 |
| `test_importing_captions_adds_and_takes_back_exactly.py` | 匯入字幕檔、拖動多句字幕：加進來的東西完整，原本的內容一個都不少；復原後每一句、順序和選取都和原來一樣。 | 13 |
| `test_a_copied_caption_is_complete_and_separate.py` | 複製貼上的字幕：內容、譯文、逐字時間、樣式一樣都不少，只是換了時間；之後改哪一邊都不影響另一邊，復原後不留痕跡。 | 8 |
| `test_writing_punctuation_never_moves_a_word.py` | 把標點或空格寫進文稿時，每個字仍留在它被說出來的時間；文字真的改了就不能沿用舊時間。 | 6 |
| `test_large_changes_are_remembered_row_by_row.py` | 整份字幕一次換掉的操作（自動斷句、分組、匯入）：復原紀錄只存有變的句子，但復原、重做、中途失敗後，每一句都要和完整備份的結果一模一樣，也不把別的操作後來改的內容帶進歷史。 | 5 |
| `test_track_buttons_can_always_be_taken_back.py` | 軌道上的每個開關（顯示、鎖定、靜音、獨奏、改名）：按下去只動那一條軌道，復原、重做、跳歷史、重開都回得來。 | 5 |
| `test_undo_redo_returns_every_value.py` | 復原回到操作前、重做回到操作後，每一個值都一樣。 | 4 |

## 個人化學習與詞庫

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_glossary_fixes_only_what_it_can_prove.py` | 詞庫修正與聯網查證：只改聽起來一樣、又有根據的字；查證時絕不連到內部網路，也不會因為一個巨大的網頁卡住。 | 23 |
| `test_the_word_box_reads_what_people_write.py` | 術語庫的輸入框：混著寫的清單、標題、表格、文章都要讀對；讀不出來的要說出來；再讀一次自己寫出的內容要一模一樣；按下「記住」寫進去、復原要拿得乾乾淨淨。 | 7 |
| `test_a_correction_is_never_lost_or_misplaced.py` | 改過的字、確認過的寫法、使用者按下的停止：後面的步驟不可以把它們弄丟、放錯位置或當作沒發生。 | 6 |
| `test_building_a_glossary_keeps_only_real_terms.py` | 智能建詞：從網頁與貼上的資料抓出詞，不混進雜訊；AI 只能整理、不能編造；失敗時說出真正原因，原本的候選一個都不少。 | 4 |
| `test_damaged_glossary_is_never_replaced.py` | 詞庫檔壞掉（當機寫到一半、被別的程式改壞）時，任何寫入都不可以把它換成一份空的。 | 2 |

## 其他

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_locked_line_is_not_translated_again.py` | 鎖定的字幕（單句鎖定，或整條軌道鎖定）按「重翻此句」時：不送出、不改字，也不多一步復原。 | 0 |
| `test_cancel_leaves_no_process.py` | 取消匯出後，背景不可以留下還在跑的編碼或解碼程序（歷史問題：取消匯出後程序殘留）。 | 0 |
| `test_locks_hold_for_every_edit.py` | 鎖定的軌道，不管用哪一種剪輯操作都不會變；連動的畫面與聲音永遠對齊。 | 0 |
| `test_rotation_leaves_scale_curve.py` | 只轉動畫面，不可以動到縮放動畫（歷史問題 F30）。 | 0 |
| `test_the_assistant_edits_like_a_person.py` | 請兔白助理改字幕，要和自己動手改一樣：畫面馬上更新、每次修改各是一步、能復原。 | 0 |
| `test_track_rows_are_put_right_on_opening.py` | 工程檔裡的片段資料缺漏或互相矛盾（舊版本寫的、別的程式改過的）：打開後長度、速度與位置必須一致，最後一段也一樣；編號重複或種類不對就不能打開，免得改到別的片段。 | 0 |
| `test_translation_batches_cover_every_line_once.py` | 送去翻譯的每一批：要翻的字幕恰好各出現一次，不超過上限，旁邊附上該有的前後文，也不附多餘的。 | 0 |
| `test_undone_style_stays_undone.py` | 復原過的樣式修改不可以隨著下一次修改再回來（歷史問題 F29）。 | 0 |
| `test_unusual_text_survives_every_way_of_saving.py` | 少見的文字、符號與數字，用一般存檔、精簡存檔（有沒有加速套件都一樣）與復原檔，讀回來都要一模一樣。 | 0 |

## 匯出邊界

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_the_right_encoder_and_queue_state.py` | 匯出：只使用這台電腦真的能用的編碼器；背景佇列每一筆的狀態、重試與完成通知都要對。 | 18 |
| `test_other_editors_get_the_same_cut.py` | 匯出給別的剪輯軟體（Premiere 的 XML、Resolve 的 OTIO、SRT）：反過來讀匯出檔，每個片段都要在原本的位置、放原本那段素材。 | 17 |
| `test_overlays_appear_on_their_own_frame.py` | 匯出時疊上去的動畫字幕：每一格都要疊在自己那一刻，不能早一格、晚一格或少第一格。 | 16 |
| `test_fast_export_copies_only_the_right_pictures.py` | 快速匯出直接複製未改動的畫面：每一格都要是該放的那一格，而且只能複製能獨立播放的完整段落。 | 14 |
| `test_small_answers_land_on_the_right_line.py` | 小工具的答案要落在對的那一列：混元翻譯按編號對回字幕、不多給不亂給；字幕時間紀錄寫得出每一步改了哪幾句；同一位置反覆跳轉會停手；單一片段音量按時間排好；某一刻的畫面只準備那一刻看得到的素材。 | 11 |
| `test_a_broken_film_is_never_called_finished.py` | 匯出完成前的成片檢查：好的影片一定放行、寫出的資訊正確；少一段、多一段、壞一塊、少了聲音的影片不能當成完成。 | 9 |
| `test_every_picture_is_shown_on_time.py` | 拼接匯出前要確認每格畫面的時間都正確；匯出後要能發現壞掉、重疊或缺少的資料。 | 8 |
| `test_captions_appear_on_exactly_their_frames.py` | 匯出時把整片字幕疊成一條圖片流：每一格看到的都要和「把那一刻該出現的字幕逐張疊起來」完全一樣；不重複壓同一張圖；取消會停；片段開頭只往前多讀一點點，但一定讀得到要的那一格。 | 6 |
| `test_every_subtitle_file_says_what_the_screen_says.py` | 匯出字幕檔：每種格式、每種語言、每種分檔方式，別的程式讀到的時間、文字、順序都和畫面上一樣；事先列出的檔名就是真正寫出的檔名。 | 6 |
| `test_every_exported_picture_comes_from_the_right_moment.py` | 分段匯出：每一格畫面都要來自時間軸那一刻的片段；沒字幕的段落才可以不畫字幕；分段接回來一格不少、時間不跳。 | 5 |
| `test_a_replaced_file_or_a_long_drag_is_one_honest_step.py` | 重新連結素材、一直拖著字幕、匯入字幕、AI 重新斷句：畫面上看到的要跟著變，按一次復原就完全回到之前。 | 4 |
| `test_ten_bit_export_stays_ten_bit.py` | 匯出設定選了 10 位元，就算改用系統內建的硬體編碼器也要是 10 位元，不能悄悄變成 8 位元。 | 2 |

## 取消、子程序與資源回收

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_background_work_steps_aside_and_ends.py` | 背景工作：取消後程序真的結束、不會卡住也不會多等；播放或拖曳時讓路、結束後立刻接著做；同一張顯示卡一次只給一個模型用，用完會放開；卡死的匯出才停，慢但有動靜的不停。 | 15 |
| `test_recognition_ends_with_the_true_outcome.py` | 辨識在獨立程序裡跑。 | 5 |
| `test_a_film_made_in_parts_is_the_same_film.py` | 分段同時壓制：接起來的影片要和一次壓完的一模一樣——每一格都在、順序對、跨接縫的字幕不斷、聲音沒有接痕；任何一段失敗或按了取消，舊的成片原封不動，也不留下暫存檔與程序。 | 3 |
| `test_an_export_uses_what_was_there_when_it_began.py` | 匯出字幕：用的是按下匯出那一刻的內容，之後再改也不影響；匯出程序當掉、卡住或取消時說得出原因、不留下程序與暫存檔，也不動到別人的檔案。 | 2 |
| `test_cleaning_the_cache_never_touches_your_files.py` | 自動清理快取：該清的清掉、還會用到的留下，使用者自己放進去的、換過內容的、用連結指到別處的東西一律不碰。 | 2 |
| `test_helper_programs_always_give_an_answer_or_go_away.py` | 背景程序（整理字幕資料的、跑辨識模型的）：答案一定是這次要求的；壞掉、卡住、取消之後不留下程序，下一次照樣能用。 | 2 |

## 字幕 ID 與字幕拼接

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_polishing_a_translation_never_loses_a_line.py` | 精翻（直譯→審校→潤色）與字幕來源：任何一批失敗、回覆不完整或中途取消，每一句都還有可用的譯文，而且說得出哪幾句沒有潤色。 | 28 |
| `test_long_projects_edit_like_short_ones.py` | 長工程（64 條字幕以上）用另一套字幕結構編輯；同一段內容的剪輯結果必須和短工程一樣。 | 16 |
| `test_a_large_project_returns_to_quick_editing.py` | 大工程被某個功能改成一般模式之後，等使用者停手就要自動換回快速模式；內容、復原和正在做的事都不能受影響。 | 12 |
| `test_caption_index_agrees_with_a_plain_list.py` | 字幕索引樹是為了讓長片剪輯夠快；答案必須和「把整份清單重做一遍」完全一樣。 | 11 |
| `test_what_changed_between_two_caption_versions.py` | 長片用「版本」存字幕：兩版之間哪幾句變了、讀某一列時間、復原時保留使用者另外改的東西，都要和直接比對整份資料一樣。 | 8 |
| `test_every_word_stays_with_its_sound.py` | 不管字幕怎麼移動、切開、合併、波紋刪除、復原，每個字的時間都要跟著它原本的聲音走。 | 7 |
| `test_a_quick_edit_equals_the_ordinary_one.py` | 大工程的快速路徑（只換被改到的幾句）和一般路徑必須得到完全一樣的字幕、字詞時間、復原結果與編輯歷史。 | 6 |
| `test_tidying_keeps_every_word_and_its_time.py` | 整理下載字幕：標籤拿掉、重新斷句，但每個字和它的時間都要留著；沒選到的不動，復原後一模一樣。 | 5 |
| `test_overlapping_lines_are_handled_the_same_in_a_large_project.py` | 兩個人說話有一點重疊時，前一句會提早讓位。 | 4 |
| `test_the_picture_is_made_from_the_current_project.py` | 預覽、匯出、存檔用的快照是一步一步更新的；每一步之後都必須和「從頭重新讀一次工程」完全一樣，否則畫面或檔案會停在舊的內容。 | 3 |

## 字幕與音訊時間映射

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_waveform_clicks_set_the_right_times.py` | 「精確打軸」：直接在波形上點、拖，設定字幕的開始與結束。 | 24 |
| `test_every_moment_maps_to_the_right_source.py` | 片段的時間換算：畫面、聲音、字幕、匯出都靠它決定「這一刻要看素材的哪裡」。 | 18 |
| `test_timing_tools_follow_the_measured_voice.py` | 「智能修軸」與刀片吸附：以量到的語音為準，不製造重疊，不改到沒選的句子，也不切在字的中間。 | 18 |
| `test_heard_text_goes_to_the_right_caption.py` | 另一套辨識聽到的整段文字，要依時間切給正確的字幕：不能少字、不能重複、不能拿隔壁句的話來比對。 | 8 |
| `test_each_caption_gets_its_own_part_of_what_was_heard.py` | 一段很長的辨識文字分給好幾句字幕核對：每句只拿自己那一段，接起來剛好是整段，不漏、不重複、不把英文字或玩家 ID 切開。 | 6 |

## 工程交易（本倉庫由 Python 實作）

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_highlights_make_the_cut_they_promise.py` | 精彩片段：按「生成剪輯」得到的就是選的範圍，字幕跟著聲音走；回到完整錄影時一個字、一毫秒都不少。 | 7 |
| `test_a_failed_edit_leaves_no_trace.py` | 一次編輯不是整個成功，就是完全沒發生：中途失敗後，工程、選取、畫面索引都要和之前一模一樣，下一次編輯也要正常。 | 4 |
| `test_every_later_change_reaches_the_file.py` | 打開工程後一路改、一路存：每一次存出來的檔案，都要有到那一刻為止的每一項修改，不多也不少。 | 1 |

## 工程持久化

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_leaving_a_project_never_loses_work.py` | 關視窗、開別的工程之前的「保存／不保存／取消」：保存了才走、取消就原封不動、不保存才丟掉，而且只丟這個視窗自己的備份。 | 13 |
| `test_a_saved_scheme_knows_the_right_people.py` | 常用方案跨集記住說話人、字幕顏色、斷句習慣：不能把甲認成乙，沒把握時要請使用者確認，使用者沒勾的不能存。 | 11 |
| `test_every_project_field_survives_saving.py` | 存檔後重新打開，工程的每一個欄位都要還在（歷史問題：工程儲存落掉欄位）。 | 11 |
| `test_a_file_changed_elsewhere_is_never_overwritten.py` | 詞庫檔可能同時被別的程式改過；匯出的暫存檔可能被換成別的東西。 | 10 |
| `test_saving_in_any_order_keeps_the_last_version.py` | 按儲存、繼續改、復原、磁碟偶爾寫不進去——任意順序之後：檔案是最後一次存成功的版本，畫面說「已保存」時檔案就一定和現在一樣，每次儲存都有回音。 | 8 |
| `test_a_project_card_brings_back_what_was_lost.py` | 專案庫打開一個不完整的舊工程時（字幕沒存進去、素材長寬是 0），要從它自己留下的檔案找回來；完整的工程不能被舊資料蓋掉。 | 7 |
| `test_a_large_project_keeps_every_side_note.py` | 大工程只在需要時才解開附帶資料（譯文、檢查結果、設定…）。 | 3 |
| `test_every_setting_is_kept_or_explained.py` | 設定：使用者改了什麼就存什麼；不能用的值要說出來，不可以安靜地換掉，也不可以連累別的設定。 | 2 |

## 快取

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_small_clocks_agree_with_the_plain_answer.py` | 時間軸上各種快速算法，都拿最笨但一定對的算法來對：找還沒結束的片段、片段對齊到來源格線、進出點、吸附的先後、音量曲線的每一刻、長片分段後的編號、預覽暫存什麼時候可以換上去。 | 26 |
| `test_opening_a_project_reads_what_is_on_disk.py` | 打開工程：讀到的永遠是磁碟上現在的內容；大檔、小檔、背景讀取、記憶體裡留著的那份，結果都一樣。 | 20 |
| `test_paid_and_saved_work_is_checked_before_it_is_used.py` | 已付費的辨識、已存下的譯文與片段：確定沒有送達才重送，確定完整才算完成，複製時一樣都不少。 | 16 |
| `test_cached_preview_is_never_an_old_picture.py` | 預覽快取：只要畫面會不一樣，就不能拿舊的那塊來播；畫面沒變的地方不必重算。 | 14 |
| `test_source_waveform_is_the_right_sound.py` | 來源素材的波形：畫的是那個檔案、那條音軌、那段時間；檔案換了要重畫；快取壞了要重新算，不能從此畫不出來。 | 11 |
| `test_a_damaged_cache_never_gives_wrong_content.py` | 快取檔壞了（寫到一半被關掉、磁碟出錯、被別的程式改過）只能當作沒有，重新計算；不能拿出錯的內容，也不能讓工作失敗。 | 4 |
| `test_shared_results_are_made_once_and_kept_in_bounds.py` | 共用的暫存（預覽、波形、背景算好的畫面）：同一個結果只算一次、失敗不會留下壞結果、超過上限先丟最久沒用的、正在用的不丟、檔案不見了就重做。 | 2 |
| `test_waveform_shows_sound_where_it_is.py` | 波形要畫在聲音真正發生的時間：放到多大、讀哪一段、生成到一半、取消後重來都一樣。 | 2 |

## 時間軸剪輯

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_cut_in_the_text_lands_where_it_is_heard.py` | 在文字中間切開字幕：切點要落在聽得到的地方（停頓的正中間）；切不開的不硬切並給出可行的選擇；兩邊都有字、都夠長；只能估算時要說明是估算；切完再復原一切如初。 | 13 |
| `test_an_ai_cut_keeps_everything_when_done_again.py` | AI 剪輯稿：編到時間軸後，畫面要是稿子寫的那樣；讀回來再編一次，時間軸不能變；給 AI 看的時間表要說實話。 | 13 |
| `test_the_timeline_finds_what_is_there.py` | 時間軸上「這裡是哪一段、有哪些候選片段與標記」的快速查詢，要和一段一段慢慢找的答案相同；每次編輯後也一樣。 | 12 |
| `test_a_lock_also_holds_for_the_small_edits.py` | 鎖定要連小動作也擋得住：刪掉或停用一個片段、改效果、停格；波紋刪除時鎖住的人不只字幕留著，他的譯文也要留著；使用者鎖住時間的字幕，不能為了讓下一句提早開始而被縮短。 | 10 |
| `test_touching_is_not_overlapping.py` | 時間軸上「剛好相接」和「重疊 1 毫秒」是兩回事：貼著前後片段放進去要成功，壓到 1 毫秒就要換軌或拒絕；播放頭正好停在片段的頭尾時，往後選取、裁掉前後、拉長聲音，都不能多算或少算那一段。 | 10 |
| `test_a_clip_is_as_long_as_its_sound.py` | 聲音比畫面晚開始的檔案、改過速度的片段、好幾條聲音的檔案：每一段在時間軸上的長度與位置都要對。 | 7 |
| `test_a_sound_can_only_grow_into_free_space.py` | 單獨的聲音片段拉長、縮短：只能長到素材盡頭或旁邊的片段，別的軌道一動也不動，復原後完全一樣。 | 7 |
| `test_a_nested_sequence_loses_nothing.py` | 把幾個片段收成嵌套序列：裡面的片段、轉場、名稱與時間都完整；裡面改短了，外面的片段跟著改；復原後和原來一樣。 | 4 |
| `test_the_last_one_counts_as_much_as_the_first.py` | 最後一句、最後一段、最後一個字也要算：匯出不能漏掉最後一句，衝突或鎖定只發生在最後一個時也要擋下來。 | 4 |
| `test_a_transition_shows_both_sides_correctly.py` | 轉場期間，前一段要自然播下去、後一段要提早進來，兩邊都不跳格、不讀到素材外面。 | 2 |
| `test_a_limit_is_exactly_where_it_is_said_to_be.py` | 規則寫的是「最多」「一半以上」「結束不晚於開始」，剛好等於的那一個要算對邊：差一個就會多送一次付費請求、留下沒有內容的片段，或把使用者已經決定過的剪輯候選當成新的。 | 1 |

## 智慧聽校

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_suggestion_never_changes_more_than_allowed.py` | 智能校對的建議：沒打開的開關（標點、口吃）絕不能被改；沒有證據不能多字或少字；數字、專有名詞、正常語氣詞不動；有證據的真正修正才放行。 | 14 |
| `test_ai_corrections_stay_within_what_was_heard.py` | AI 校對只能改「有根據的局部錯字」。 | 10 |
| `test_what_was_ignored_stays_ignored_and_lines_stay_together.py` | 智能校對清單：原文和它的譯文排在同一組、按時間排；忽略過的建議不再出現（同一個字換個來源也一樣），但文字改了、換了譯文層就要重新問；存下來的校對紀錄重開後一字不差。 | 10 |
| `test_leftover_single_characters_join_their_sentence.py` | 被切在外面的孤字接回自己的那句：只接同一個人、前後緊鄰的兩句；字一個都不少，時間取兩句的頭尾。 | 8 |
| `test_an_ai_line_break_is_used_whole_or_not_at_all.py` | AI 斷句：某一段的答案不能用時，那一段整段用回原本的斷法，其他段照用 AI 的；絕不會出現一句混用兩邊。 | 6 |
| `test_only_lines_that_belong_together_are_refined_together.py` | 逐句精修會把連在一起的幾句合成一段交給 AI。 | 6 |
| `test_ai_review_never_hides_unfinished_work.py` | AI 校對只完成一部分、整批失敗，或跑到一半規則改了，畫面不能當成全部完成。 | 4 |
| `test_locked_captions_are_not_refined.py` | 使用者鎖定的字幕不可以被 AI 斷句改寫，也不需要送出去（歷史問題：鎖定字幕被重新處理）。 | 1 |
| `test_the_last_check_gives_back_every_word.py` | 送出辨識結果前的最後核對：前面的整理不管怎麼弄壞字幕（漏字、重複、改數字、換人、時間亂跑），送出的每個人說的話都和識別原文一字不差。 | 1 |

## 檔案恢復

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_editor_draft_file_is_never_lost_or_revived.py` | 打字草稿檔：新的一份寫好之後才刪舊的；使用者已經放棄的草稿不能又冒出來。 | 33 |
| `test_rescue_never_loses_or_moves_a_line.py` | 字幕救援：給使用者的檔案裡，每一句都要在、時間要對；做不到就要停下來說明，不能交出少了東西的檔案。 | 28 |
| `test_users_files_when_another_program_interferes.py` | 使用者自己的檔案（設定、樣式、記憶…）損壞、被別的程式占用、或剛寫到一半時會怎樣。 | 21 |
| `test_recognition_evidence_is_never_lost_or_swapped.py` | 工程旁邊的「識別證據」附件（逐字時間等）：壞了要認得出來、能從別的完整存檔救回，而且絕不拿別的內容頂替。 | 11 |
| `test_history_returns_to_every_step.py` | 編輯歷史可以跳回任何一步，包括復原後改走別條路而留下的分支，存檔重開後也一樣。 | 10 |
| `test_which_save_replaces_a_lost_project.py` | 工程檔打不開時：怎麼稱呼它的狀況、先給哪一份、換回去之前有沒有核對。 | 8 |
| `test_history_shows_every_kind_of_work.py` | 工程的處理紀錄：畫面說得出名字的每一種工作、結果與來源，記下之後都要看得到。 | 7 |
| `test_what_is_offered_for_recovery_is_current.py` | 工程檔的讀寫把關：別的程式改過就不蓋掉、而且說得出來；要復原的備份必須是這支工程、這個檔、而且之後沒再變過；存檔用的複本和原本完全脫離，裡面不夾帶活的畫面物件。 | 7 |
| `test_what_a_file_or_a_sound_really_holds.py` | 從素材與工程本身讀出來的事實：長度、影格率、編碼器能不能用、句子說到哪裡、數字有沒有被切開。 | 6 |
| `test_every_timing_change_is_on_record.py` | 時間修改紀錄：把紀錄從頭照做一遍，要得到和工程一模一樣的時間——每一步、復原、重做、刪除都不能漏，磁碟暫時寫不進去也不能少一行。 | 2 |

## 翻譯提交

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_translation_asks_for_the_right_lines.py` | 翻譯只送出該翻的句子：匯入的譯文軌與別種語言的軌不當成原文；手改過的不送出或只給建議；停止時照實說明做了多少。 | 13 |
| `test_amounts_in_a_translation_are_the_same_amounts.py` | 譯文裡的數字、金額與百分比必須和原文是同一個量；寫法不同（萬／million／逗號小數）不算錯，數值或幣別不同就要抓出來。 | 11 |
| `test_marked_words_stay_marked_through_cut_and_join.py` | 譯文裡標了粗體、顏色的字：字幕合併、切開、再合回去之後，標的還是同一批字；譯文一個字都不丟；復原後工程和原來完全一樣。 | 3 |
| `test_one_line_can_be_translated_again.py` | 「重翻此句」：只動那一句。 | 2 |
| `test_unsaved_translation_draft_survives_refresh.py` | 譯文打到一半，畫面重新整理（例如另一條字幕剛翻譯完）時，打到一半的內容不能不見。 | 2 |

## 聲學時間

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_each_syllable_lights_when_it_is_sung.py` | 逐字高亮、停頓空格和字幕格線：每個字亮起的時刻要和唱的時刻一致，壞掉的時間資料不能硬用。 | 19 |
| `test_captions_can_be_moved_onto_the_voice.py` | 把整軌字幕對到聲音上：平移、換影格率、兩點拉伸與自動對齊，結果必須真的對到說話的地方；對不上時要老實說。 | 14 |
| `test_a_caption_gives_way_only_when_it_may.py` | 兩人字幕短暫重疊時誰讓位：只有「停留太久的尾巴」可以縮短；真的同時說話、使用者鎖定、太短讀不完，都不准動。 | 13 |
| `test_a_cut_is_offered_only_where_sound_agrees.py` | 哪些位置可以單獨切開：第二個對齊器同意、或那裡真的有停頓才算；時間從哪裡來也要說清楚，估算的不能說成量到的。 | 13 |
| `test_a_guess_is_never_called_a_measurement.py` | 對齊時間：每句開頭和結尾要嘛是真的量到、而且落在該落的範圍，要嘛就說沒量到；重試的結果只有在和原本量到的部分對得上時才採用；補零、音量調整後換算回原本的時間不能差一格。 | 11 |
| `test_word_times_survive_a_bad_alignment.py` | 最終字級對齊：停頓在哪裡要量得準，新結果不好時不能丟掉先前量好的字時間，取消後遲到的結果不能寫回字幕。 | 10 |
| `test_a_cut_moves_only_to_a_real_pause.py` | 沒有量到時間的切點，只會往前移到一個真的停頓的結尾；停頓不清楚、會太短、已經量過、別人的句子都不動。 | 6 |
| `test_the_final_captions_are_checked_as_delivered.py` | 最後交付的字幕：該請人看的地方剛好提醒、壞掉的時間不能存、用原稿重建時不掉字不換人。 | 5 |

## 軌道鎖定與多軌聯動

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_downloaded_captions_follow_the_cut.py` | 匯入下載的影片與字幕後再剪片：每一句要留在說那句話的畫面上；被剪到的要標出來，不能無聲地錯位或消失。 | 31 |
| `test_the_playhead_stays_on_the_same_picture.py` | 剪輯後播放頭要留在同一格畫面、標記不會重複也不會跑掉、放到畫布上的圖片要是它自己的大小與位置。 | 27 |
| `test_moving_and_pasting_lands_where_it_should.py` | 拖動一整組、按 Q／W、複製貼上：落點、刪掉的範圍與貼上的內容，都用另一套獨立的算法核對。 | 25 |
| `test_dragged_tracks_and_edited_pictures_go_back_exactly.py` | 拖曳字幕軌、改片段畫面、時間軸上找附近的片段：只動該動的，鎖定的不動，找到的一個都不少，復原後一模一樣；每句實際聲音的起訖和可靠程度照量到的說。 | 22 |
| `test_every_sound_track_is_shown_as_itself.py` | 一個檔案有好幾條音軌時：每一列的波形、名稱與辨識用的音訊，都要是它自己的那一條，而且畫在它真正開始的時間。 | 19 |
| `test_selection_changes_only_what_was_picked.py` | 選了哪些東西，刪除、移動、複製就只動那些；其他片段、聲音與字幕一點都不變。 | 16 |
| `test_a_click_takes_the_whole_linked_clip.py` | 點選與取消選取：連動的畫面和每一條聲音一起選上、一起放開；鎖定的軌道選不到，其他片段不受影響。 | 14 |
| `test_a_quick_cut_equals_the_ordinary_one.py` | 播放頭切一刀有一條快速做法；切出來的工程、復原與重做，必須和一般做法完全一樣，而且切開不會改變任何一刻的內容。 | 13 |
| `test_deleted_sound_stays_silent.py` | 刪掉或停用的聲音不可以再播出來，也不可以混進匯出（歷史問題：播放已刪除音訊）。 | 2 |

## 關鍵幀與動畫

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_a_hanging_layer_follows_exactly.py` | 父子連動：綁上、換爸爸、拿掉爸爸都不能讓畫面跳動；沒有失去爸爸的圖層一個值都不能動。 | 9 |
| `test_moving_many_captions_moves_each_as_asked.py` | 調整字幕的位置、大小、角度：要求什麼，畫面上就是什麼；沒選到的、沒提到的都不能動。 | 6 |
| `test_settings_and_curves_survive_what_goes_wrong.py` | 設定檔：很多地方同時改也不互相蓋掉、寫到一半失敗不留垃圾、壞了就換回上一份能用的並留下壞的原件；音量關鍵幀：每一刻的音量、只取一段時邊上不跳；長錄音切段：每段不超過上限、一個取樣都不漏、切在安靜處。 | 6 |
| `test_changing_many_captions_look_changes_only_that.py` | 一次改很多句字幕的樣式：每一句只變使用者改的那一項，其他全部是自己的原樣；復原後一點都不差。 | 5 |
| `test_springs_and_loops_keep_to_their_keys.py` | 關鍵影格的回彈、彈跳、循環、抖動：只在停下來之後作用，不碰還在動的那一段；大小照設定成比例，最後一定回到使用者定的位置。 | 4 |

## 音訊增益與播放映射

| 測試檔 | 檢查什麼 | 守住 |
|---|---|--:|
| `test_what_you_hear_is_what_you_export.py` | 同一個工程：播放時聽到的、匯出檔案裡的，都要等於「照時間軸把每一段聲音放到它的位置」算出來的，逐個取樣比對。 | 10 |
| `test_playback_shows_what_the_timeline_says.py` | 播放計畫只是時間軸的索引：任何一刻該出現哪些畫面、哪些聲音、下一個切點在哪裡，都要和時間軸逐格對得上。 | 8 |
| `test_the_music_steps_back_for_the_voice.py` | 背景音樂自動讓位：有人說話時降下去、說完再回來。 | 8 |
| `test_the_volume_window_shows_and_keeps_the_right_level.py` | 軌道音量視窗：旁邊的音量表要顯示那一軌真正的聲音大小（含正在調的音量）；按應用才保存，取消或專案換掉就完全不留。 | 7 |
| `test_only_the_picked_sound_lane_is_heard.py` | 使用者指定一條音軌去辨識或試聽：聽到的必須剛好是那一條。 | 6 |
| `test_audio_export_delivers_or_leaves_nothing.py` | 匯出聲音：成功就是完整、正確的檔案；取消或失敗時，原本的檔案原封不動，也不留下暫存或還在跑的程序。 | 5 |
| `test_heard_sound_follows_the_buttons.py` | 每條軌道的靜音、獨奏、片段開關與音量怎麼按，試聽與匯出聽到的就是哪些聲音。 | 5 |
| `test_clock_follows_the_latest_jump.py` | 按下暫停（或播放）後、播放器還沒回覆就跳到別處：之後的時間要跟著新的狀態走，不能卡在舊的等待。 | 4 |
| `test_locked_waiting_or_untouched_things_stay_as_they_are.py` | 不該動的就不動：鎖住的軌道不能加轉場或收掉空隙、還在排隊的任務不算中斷、沒改過的譯文不會被當成人工修改；片段不照時間順序存放時，播放清單與交給別的軟體的檔案仍照時間走。 | 4 |
| `test_an_audio_export_can_be_stopped_at_every_step.py` | 匯出聲音時，不管在哪一次檢查「有沒有按取消」時按下去，都要停下來：原本的檔案不動、沒有暫存、沒有還在跑的程序。 | 2 |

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
