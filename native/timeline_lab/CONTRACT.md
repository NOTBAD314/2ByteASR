# 時間軸核心的資料契約

這份文件列出參考模型、不變條件與轉接器共同遵守的規則，以及每條規則的來源。

- **來源欄**寫的是正式版 1.3.3（提交 `4d3ca87`）的檔案與行號，路徑省略 `twobyteasr/`。
- **ASSUMED** 表示正式程式碼沒有決定這件事，是實驗室先假設的；接上真正的 Rust 核心時要逐條確認。
- **待決**表示模型目前跟著正式版走，但獨立審查認為行為可疑，需要產品負責人決定（見最後一節）。

## 1. 尚未連接的部分

| 部分 | 狀況 |
|---|---|
| Rust 時間軸核心 | 倉庫與可讀取的其他倉庫裡都沒有。`native/twobyte_engine` 是畫面合成引擎，不含工程資料。實驗室以現行 Python 正式核心作為被測對象；Rust 核心接上時實作 `TimelineCore` 或 README 的管道協定即可。 |
| 2BYTES01 檔案格式 | 找不到格式說明或實作。`tl-store` 的存檔格式是暫代品（ASSUMED），只用來證明故障注入本身有效；真正的存檔要實作 `ProjectStore`。現行 JSON 工程檔的存檔則直接用正式程式碼測試（`regressions/test_studio_saves.py`）。 |
| 交易信封（revision、request id、project id） | 正式版直接呼叫命令，沒有這層。Python 核心的過期、重複、跨工程檢查由轉接器提供，**不能當成正式版已具備這些保護的證據**。 |
| 改變速度 | 正式版的資料模型有 `playback_rate`，但沒有找到對應的編輯命令；轉接器自行組成這個命令，之後的正規化、歷史與存檔走正式程式碼。 |

## 2. 資料

| 規則 | 來源 |
|---|---|
| 時間是整數毫秒，區間左閉右開 `[start, end)` | `projects/studio_project.py` 的 `VideoClip`、`AudioClip`、`StudioCue` |
| 片段：`timeline` 長度 × 速度 = `source` 長度，誤差不超過 `max(1, 速度)` 毫秒 | `projects/studio_project.py:237`、`:364` |
| 速度 0.01～8（契約用千分之一整數） | `projects/studio_project.py:230` |
| 來源時間在 `[0, 素材長度]` 之內 | `projects/studio_project.py` 的 `validate` |
| 聯動聲音與畫面同檔、同時間、同速度，且在配對的聲音軌上 | `projects/studio_project.py:994` |
| 畫面關鍵幀用**來源時間**，音量關鍵幀用**工程時間** | `timeline/clip_effect_command.py`、`timeline/audio_keyframes.py` |
| 音量 −60～+24 dB | `timeline/audio_keyframes.py:24` |
| 字幕時間與逐字時間都在工程時間軸上；逐字的 `char_start..char_end` 指向字幕文字 | `timeline/studio_caption_timeline.py` |

## 3. 交易（ASSUMED）

- 每次成功提交，revision 加一；拒絕、重複、查詢都不加。
- `base_revision` 與目前不同（過舊或過新）→ 拒絕 `stale`，工程不變。
- 同一個 `request_id` 再送同一個命令 → `duplicate`，不重複生效；送**不同**命令 → 拒絕。
- `project_id` 不符 → 拒絕 `wrong_project`。
- 拒絕要帶原因：找不到物件、已鎖定、過期、跨工程、無事可做，彼此不可混用。

## 4. 命令

| 命令 | 規則 | 來源 |
|---|---|---|
| Q／W | 目標是播放頭下的片段或空隙；指定軌道優先，其次畫面優先於聲音，再按軌道順序；播放頭在邊界上則拒絕。只移除一段時間，所有參與的軌道左移同樣長度 | `timeline/studio_ripple_target.py:66`、`timeline/studio_clip_edit.py:217` |
| Q／W 的參與者 | 未鎖定的畫面軌；其後仍有片段的聯動聲音被鎖定時，該畫面軌不動。獨立聲音不動。字幕依說話人的「跟隨」與鎖定決定 | 同上 |
| 普通切割 | 切穿所有未鎖定畫面軌與其聯動聲音，兩半的來源在切點相接 | `timeline/studio_clip_edit.py:217`、`timeline/razor_splice.py` |
| 切割獨立聲音 | 只切這一段 | `timeline/studio_clip_edit.py:615` |
| 普通刪除 | 留下空隙；被清空的軌道與其空配對一起消失，但第一條軌、鎖定軌、有音量關鍵幀的軌留下；空軌的最後一個音量關鍵幀被刪除時，該軌隨之消失，復原後回來 | `timeline/studio_selection.py:138`、`timeline/studio_media_pool.py:545` |
| 波紋／區域刪除 | 多段一起移除並合攏，從後往前 | `timeline/studio_clip_edit.py:328` |
| 裁剪 | 新邊界的來源時間由片段的精確直線算出；不得碰到鄰居或超出來源 | `timeline/studio_clip_edit.py:543` |
| 移動、複製 | 選取的片段、聲音與字幕位移相同；整組不得越過 0；同軌畫面不得重疊 | `timeline/studio_selection.py:73`、`:185` |
| 貼上 | 只能貼回同一工程；第一個物件落在播放頭；軌道已消失則重建；不得壓在既有聲音上 | `timeline/media_clipboard.py:88` |
| 移到另一軌 | 原順序與間距保留 | `timeline/studio_clip_edit.py:434` |
| 更換來源 | 變短則裁掉超出的來源；變長且片段原本用到檔尾、又是該軌最後一段時跟著變長 | `timeline/studio_media_pool.py:982` |
| 鎖定畫面軌 | 配對的聲音軌一起鎖定／解鎖 | `timeline/studio_media_pool.py:737` |
| 拆出聲音 | 聯動聲音變成獨立聲音，位置與來源不變 | `timeline/studio_media_pool.py` |
| 拆分字幕 | 不切開表情符號與組合字元；兩半都不可空白；被切到的字沒有時間 | `timeline/studio_commands.py:908`、`:1683` |
| 合併字幕 | 依時間順序接合；以空格分詞的語言之間補一個空格 | `timeline/studio_commands.py:968`、`:1701` |
| 改字幕時間 | 至少 50 毫秒 | `timeline/studio_commands.py:2231` |
| 字幕遇到波紋 | 只有完全在移除區間外的字留下；一個字都不剩時文字保留一次、不帶逐字時間 | `timeline/studio_caption_timeline.py:463` |
| 手動譯文 | 每行去頭尾空白、去空行；空字串＝清除。清除是人的決定：拆分、合併、波紋切斷後都保留，機器譯文不再填入（1.3.3 在拆分時漏掉，見缺陷 28） | `subtitle_rules/subtitle_translation.py:949` |
| 背景結果 | 只寫入當初要求、內容未變、未鎖定、沒有人手動改過的字幕；翻譯連前後各三句都要未變；AI 剪輯提案要求整個工程未變 | `subtitle_rules/subtitle_translation.py:2709`、`studio/text_edit_submission.py:23` |
| 復原 | 最多 500 步；重開後復原堆疊清空，歷史分支保留 | `studio/studio_ui.py:828` |
| 跳到歷史節點 | 任何分支上的任何節點都能到達，本身是可復原的一步 | `studio/history_drawer_ui.py:407` |

## 5. 不靠模型的不變條件

`tl-contract/src/invariants.rs` 與 `effects.rs` 只看命令前後的工程，不呼叫模型。

| 需求 | 規則名稱 |
|---|---|
| 鎖定軌不被修改 | `locked_lane`、`lock_is_set` |
| ID 唯一性 | `unique_ids`、`linked_audio_has_owner`、`one_linked_sound_per_clip` |
| 來源時間不越界 | `source_inside_file`、`asset_exists`、`keys_in_order` |
| 字幕起訖合法、沒有負時間 | `cue_interval`、`cue_text`、`word_time`、`word_index`、`word_text`、`timeline_interval` |
| Q/W 不影響其他軌 | `ripple_only_removes`、`ripple_takes_one_stretch_out` |
| 分割前後來源正確 | `razor_makes_two_halves`、`razor_keeps_source`、`razor_keeps_lanes` |
| 未修改的物件保持一致 | `other_clips_stay`、`other_captions_stay`、`other_files_stay`、`no_unasked_clips`、`no_unasked_captions`、`volume_keys_stay`、`caption_edit_keeps_media` |
| 拆分／合併不丟內容 | `division_keeps_all_text`、`division_keeps_the_translator` |
| 沒有新的重疊 | `no_new_overlap` |
| 時間換算沒有累積漂移 | `rate`、`rate_matches_span`、`linked_audio_matches_picture`，加上模型的精確直線 |
| 拒絕、重複、過期不改變工程 | `refused_changes_nothing`、`silent_command_changes_nothing`，並直接比較整個工程 |
| 復原、重做、分支、重開、副本 | 直接與核心自己先前顯示過的同一狀態逐欄位比較 |

## 6. 模型不預測的情況

有些輸入沒有唯一正確答案（例如捨入可能讓切點落在任一側）。模型會回答「不預測」，產生器便不送出，並記下次數；`report` 會列出每種原因與次數。比較放寬只有兩處：非 1 倍速且來源邊界曾經捨入的片段，以及拆分／合併後由估計分配的譯文。

## 7. 待決：模型跟著正式版走，但需要負責人決定

獨立審查列出的可疑行為。Rust 核心若決定改變其中任何一條，要同時改模型。

| 編號 | 目前行為 |
|---|---|
| Q1 | 慢速聯動片段內很短的波紋切除（例如 0.1 倍速內 3 毫秒）被拒絕；同樣形狀的獨立聲音卻會接受 |
| Q2 | 上層軌的片段剛好在播放頭結束時，Q/W 拒絕，即使下層仍在播放 |
| Q4 | 不能把片段移到只有無聲畫面的軌，即使該片段本身也無聲 |
| Q5 | 一段被鎖定的聲音會擋住同軌組其他無關片段的波紋與換軌 |
| Q6 | 波紋切在字幕內部時，字幕遠端的邊界也會縮到第一個／最後一個字 |
| Q7 | 所有字都被切掉的字幕仍留下完整文字，可能只剩 1 毫秒 |
| Q8 | 切點旁的標點會消失 |
| Q9 | 有逐字時間與沒有逐字時間的字幕合併後，逐字時間全部消失 |
| Q10 | 「單獨選取」（Alt）對複製與移動無效；單獨移動聯動聲音會產生一個沒有效果的復原步驟 |
| D1 | 音量關鍵幀留在工程時間，不跟著聲音移動 |
| D2 | 移動與複製可以把獨立聲音疊在另一段聲音上，貼上則拒絕 |
| D3 | 群組中不存在的 ID：移動／刪除／複製忽略，換軌與字幕命令則拒絕 |
| D4 | 群組中有鎖定字幕：平移與刪除選取會跳過它，刪除字幕與合併則整個拒絕 |
| D5 | 解鎖畫面軌會連使用者另外鎖定的聲音軌一起解鎖 |
| D6 | 改字幕時間至少 50 毫秒，新增與拆分卻允許 1 毫秒 |
| D7 | 換成較長的檔案時，該軌最後一段自動變長 |
| D8 | 同一時間再加音量關鍵幀會被拒絕，畫面關鍵幀則是取代 |
| D9 | 同一 `request_id` 配不同命令：契約假設拒絕（ASSUMED） |
| 譯文拆分 | 無法按句分開的譯文整段留在左半，右半等待新譯文 |
